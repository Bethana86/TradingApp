#!/usr/bin/env python3
"""NiftyAI Daily EOD Batch Pipeline.

Fetches end-of-day OHLCV market data for all Nifty 50 constituents, computes
technical indicators (daily returns, SMA-20, SMA-50, RSI-14), performs an
idempotent MERGE load into BigQuery, and refreshes BigQuery ML / TimesFM
forecasts.

Designed to be both:
  1. Runnable standalone via CLI / Cloud Run Jobs / Cloud Scheduler
  2. Importable by FastAPI backend batch endpoints (`run_daily_batch`)
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import os
import sys
import time
from typing import Any, Sequence
import uuid

# Canonical NSE Nifty 50 constituent symbols (Yahoo Finance .NS suffix)
NIFTY_50_SYMBOLS: tuple[str, ...] = (
    "ADANIENT.NS",
    "ADANIPORTS.NS",
    "APOLLOHOSP.NS",
    "ASIANPAINT.NS",
    "AXISBANK.NS",
    "BAJAJ-AUTO.NS",
    "BAJFINANCE.NS",
    "BAJAJFINSV.NS",
    "BEL.NS",
    "BHARTIARTL.NS",
    "CIPLA.NS",
    "COALINDIA.NS",
    "DRREDDY.NS",
    "EICHERMOT.NS",
    "ETERNAL.NS",
    "GRASIM.NS",
    "HCLTECH.NS",
    "HDFCBANK.NS",
    "HDFCLIFE.NS",
    "HEROMOTOCO.NS",
    "HINDALCO.NS",
    "HINDUNILVR.NS",
    "ICICIBANK.NS",
    "INDIGO.NS",
    "INFY.NS",
    "ITC.NS",
    "JIOFIN.NS",
    "JSWSTEEL.NS",
    "KOTAKBANK.NS",
    "LT.NS",
    "M&M.NS",
    "MARUTI.NS",
    "NESTLEIND.NS",
    "NTPC.NS",
    "ONGC.NS",
    "POWERGRID.NS",
    "RELIANCE.NS",
    "SBILIFE.NS",
    "SBIN.NS",
    "SHRIRAMFIN.NS",
    "SUNPHARMA.NS",
    "TATACONSUM.NS",
    "TATAMOTORS.NS",
    "TATASTEEL.NS",
    "TCS.NS",
    "TECHM.NS",
    "TITAN.NS",
    "TRENT.NS",
    "ULTRACEMCO.NS",
    "WIPRO.NS",
)

logger = logging.getLogger("niftyai.daily_batch")


@dataclass(slots=True)
class BatchConfig:
    """Runtime configuration for the Nifty 50 daily batch job."""

    project_id: str = field(
        default_factory=lambda: os.getenv("GOOGLE_CLOUD_PROJECT", "")
    )
    dataset: str = field(default_factory=lambda: os.getenv("BQ_DATASET", "niftyai"))
    location: str = field(
        default_factory=lambda: os.getenv("BQ_LOCATION", "asia-south1")
    )
    lookback_days: int = 90
    forecast_horizon: int = 7
    confidence_level: float = 0.95
    max_workers: int = 5
    failure_threshold_ratio: float = 0.20
    dry_run: bool = False
    skip_models: bool = False
    symbols: tuple[str, ...] = field(default_factory=lambda: _resolve_default_symbols())


@dataclass(slots=True)
class BatchResult:
    """Execution summary returned by `run_daily_batch`."""

    started_at: str
    finished_at: str
    duration_seconds: float
    symbols_requested: int
    symbols_succeeded: int
    symbols_failed: list[str]
    rows_fetched: int
    rows_loaded: int
    forecasts_generated: int
    errors: list[str]
    exit_code: int

    def to_dict(self) -> dict[str, Any]:
        """Serialize batch execution summary into a JSON-safe dictionary."""
        return {
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 3),
            "symbols_requested": self.symbols_requested,
            "symbols_succeeded": self.symbols_succeeded,
            "symbols_failed": self.symbols_failed,
            "rows_fetched": self.rows_fetched,
            "rows_loaded": self.rows_loaded,
            "forecasts_generated": self.forecasts_generated,
            "errors": self.errors,
            "exit_code": self.exit_code,
        }


def _resolve_default_symbols() -> tuple[str, ...]:
    """Read symbol overrides from `NIFTY50_SYMBOLS` env var or return defaults."""
    override = os.getenv("NIFTY50_SYMBOLS", "").strip()
    if not override:
        return NIFTY_50_SYMBOLS
    parsed = tuple(s.strip() for s in override.split(",") if s.strip())
    return parsed or NIFTY_50_SYMBOLS


def configure_logging(level: str = "INFO", json_logs: bool = False) -> logging.Logger:
    """Configure structured console or Cloud Logging compatible log output."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger = logging.getLogger("niftyai")
    root_logger.setLevel(numeric_level)

    if not root_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        if json_logs:
            formatter = logging.Formatter(
                '{"severity":"%(levelname)s","logger":"%(name)s","message":%(message)s}'
            )
        else:
            formatter = logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)

    return logger


def _compute_rsi(close_series: Any, period: int = 14) -> Any:
    """Compute Wilder-style 14-day Relative Strength Index on a pandas Series."""
    delta = close_series.diff()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)

    avg_gain = gains.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = losses.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0.0, float("nan"))
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.where(avg_loss != 0.0, 100.0)


def fetch_symbol_history(symbol: str, lookback_days: int = 90) -> list[dict[str, Any]]:
    """Fetch OHLCV history and technical indicators for a single NSE symbol."""
    try:
        import yfinance as yf
    except ImportError as exc:
        raise RuntimeError(
            "Missing required dependency 'yfinance'. Install project dependencies first."
        ) from exc

    # Request slightly extra calendar history so SMA-50 and RSI-14 warm up cleanly
    fetch_days = max(lookback_days + 80, 150)
    ticker = yf.Ticker(symbol)
    df = ticker.history(period=f"{fetch_days}d", interval="1d", auto_adjust=False)

    if df is None or df.empty:
        raise ValueError(f"No historical price rows returned for {symbol}")

    df = df.sort_index().copy()
    close_col = df["Close"].astype(float)
    adj_close_col = (
        df["Adj Close"].astype(float) if "Adj Close" in df.columns else close_col
    )

    df["daily_return"] = close_col.pct_change() * 100.0
    df["sma_20"] = close_col.rolling(window=20, min_periods=1).mean()
    df["sma_50"] = close_col.rolling(window=50, min_periods=1).mean()
    df["rsi_14"] = _compute_rsi(close_col, period=14)

    # Keep only the requested trailing trading sessions after indicator warmup
    df = df.tail(lookback_days)
    ingested_at = datetime.now(timezone.utc).isoformat()

    records: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        trade_date = idx.date().isoformat() if hasattr(idx, "date") else str(idx)[:10]
        records.append(
            {
                "symbol": symbol,
                "date": trade_date,
                "open": _safe_float(row.get("Open")),
                "high": _safe_float(row.get("High")),
                "low": _safe_float(row.get("Low")),
                "close": _safe_float(row.get("Close")),
                "adj_close": _safe_float(
                    row.get("Adj Close") if "Adj Close" in row else row.get("Close")
                ),
                "volume": _safe_int(row.get("Volume")),
                "daily_return": _safe_float(row.get("daily_return"), digits=4),
                "sma_20": _safe_float(row.get("sma_20")),
                "sma_50": _safe_float(row.get("sma_50")),
                "rsi_14": _safe_float(row.get("rsi_14")),
                "currency": "INR",
                "ingested_at": ingested_at,
            }
        )

    return records


def _safe_float(value: Any, digits: int = 2) -> float | None:
    """Convert numeric values cleanly while turning NaN/inf into None for BigQuery."""
    if value is None:
        return None
    try:
        import math

        num = float(value)
        if math.isnan(num) or math.isinf(num):
            return None
        return round(num, digits)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    """Convert volume counts cleanly while filtering NaNs."""
    if value is None:
        return None
    try:
        import math

        num = float(value)
        if math.isnan(num) or math.isinf(num):
            return None
        return int(num)
    except (TypeError, ValueError):
        return None


def fetch_nifty50_data(
    symbols: Sequence[str] | None = None,
    lookback_days: int = 90,
    max_workers: int = 5,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch OHLCV data concurrently for all Nifty 50 symbols.

    Returns:
        Tuple of (all_price_records, failed_symbols).
    """
    target_symbols = tuple(symbols) if symbols is not None else NIFTY_50_SYMBOLS
    all_records: list[dict[str, Any]] = []
    failed_symbols: list[str] = []

    logger.info(
        "Fetching %d-day EOD market data for %d symbols...",
        lookback_days,
        len(target_symbols),
    )

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(fetch_symbol_history, sym, lookback_days): sym
            for sym in target_symbols
        }
        for future in as_completed(future_map):
            symbol = future_map[future]
            try:
                rows = future.result()
                all_records.extend(rows)
                logger.debug("Fetched %d rows for %s", len(rows), symbol)
            except Exception as exc:  # noqa: BLE001 - isolate per-symbol errors
                failed_symbols.append(symbol)
                logger.warning("Failed fetching %s: %s", symbol, exc)

    logger.info(
        "Market fetch finished: %d/%d symbols succeeded, %d total rows",
        len(target_symbols) - len(failed_symbols),
        len(target_symbols),
        len(all_records),
    )
    return all_records, sorted(failed_symbols)


def _get_bigquery_client(config: BatchConfig) -> Any:
    """Instantiate a BigQuery client bound to the target project and location."""
    try:
        from google.cloud import bigquery
    except ImportError as exc:
        raise RuntimeError(
            "Missing required dependency 'google-cloud-bigquery'. Install project dependencies first."
        ) from exc

    if not config.project_id:
        raise ValueError(
            "GOOGLE_CLOUD_PROJECT is not set. Pass --project-id or set GOOGLE_CLOUD_PROJECT."
        )

    return bigquery.Client(project=config.project_id, location=config.location)


def load_to_bigquery(
    rows: Sequence[dict[str, Any]],
    config: BatchConfig,
    client: Any | None = None,
) -> int:
    """Load fetched price rows idempotently into `{project}.{dataset}.stock_prices`.

    Loads records into a short-lived staging table and executes an atomic
    MERGE on `(symbol, date)` so re-runs never produce duplicate bars.
    """
    if not rows:
        logger.warning("No rows to load into BigQuery.")
        return 0

    if config.dry_run:
        logger.info("[DRY RUN] Skipping BigQuery load of %d rows.", len(rows))
        return len(rows)

    from google.cloud import bigquery

    bq = client or _get_bigquery_client(config)
    target_table = f"{config.project_id}.{config.dataset}.stock_prices"
    staging_table = (
        f"{config.project_id}.{config.dataset}._staging_stock_prices_{uuid.uuid4().hex[:8]}"
    )

    schema = [
        bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("date", "DATE", mode="REQUIRED"),
        bigquery.SchemaField("open", "FLOAT64"),
        bigquery.SchemaField("high", "FLOAT64"),
        bigquery.SchemaField("low", "FLOAT64"),
        bigquery.SchemaField("close", "FLOAT64"),
        bigquery.SchemaField("adj_close", "FLOAT64"),
        bigquery.SchemaField("volume", "INT64"),
        bigquery.SchemaField("daily_return", "FLOAT64"),
        bigquery.SchemaField("sma_20", "FLOAT64"),
        bigquery.SchemaField("sma_50", "FLOAT64"),
        bigquery.SchemaField("rsi_14", "FLOAT64"),
        bigquery.SchemaField("currency", "STRING"),
        bigquery.SchemaField("ingested_at", "TIMESTAMP", mode="REQUIRED"),
    ]

    job_config = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )

    try:
        logger.info("Loading %d rows into staging table %s...", len(rows), staging_table)
        load_job = bq.load_table_from_json(list(rows), staging_table, job_config=job_config)
        load_job.result()

        merge_sql = f"""
        MERGE `{target_table}` AS target
        USING `{staging_table}` AS source
        ON target.symbol = source.symbol AND target.date = source.date
        WHEN MATCHED THEN
          UPDATE SET
            open = source.open,
            high = source.high,
            low = source.low,
            close = source.close,
            adj_close = source.adj_close,
            volume = source.volume,
            daily_return = source.daily_return,
            sma_20 = source.sma_20,
            sma_50 = source.sma_50,
            rsi_14 = source.rsi_14,
            currency = source.currency,
            ingested_at = source.ingested_at
        WHEN NOT MATCHED THEN
          INSERT (
            symbol, date, open, high, low, close, adj_close,
            volume, daily_return, sma_20, sma_50, rsi_14, currency, ingested_at
          )
          VALUES (
            source.symbol, source.date, source.open, source.high, source.low,
            source.close, source.adj_close, source.volume, source.daily_return,
            source.sma_20, source.sma_50, source.rsi_14, source.currency, source.ingested_at
          );
        """
        logger.info("Merging staged records into %s...", target_table)
        merge_job = bq.query(merge_sql, location=config.location)
        merge_job.result()

        affected = merge_job.num_dml_affected_rows
        loaded_count = int(affected) if affected is not None else len(rows)
        logger.info("BigQuery MERGE completed (%d rows affected).", loaded_count)
        return loaded_count
    finally:
        bq.delete_table(staging_table, not_found_ok=True)


def trigger_model_updates(config: BatchConfig, client: Any | None = None) -> int:
    """Generate and persist TimesFM multi-horizon forecasts into `forecasts`.

    Uses BigQuery's zero-shot `AI.FORECAST` (TimesFM 2.5) across the latest
    price history and merges predictions with BUY/HOLD/SELL signals.
    """
    if config.skip_models:
        logger.info("Skipping BigQuery ML forecast updates (--skip-models).")
        return 0

    if config.dry_run:
        logger.info("[DRY RUN] Skipping BigQuery ML model forecast refresh.")
        return 0

    from google.cloud import bigquery

    bq = client or _get_bigquery_client(config)
    prices_table = f"{config.project_id}.{config.dataset}.stock_prices"
    forecasts_table = f"{config.project_id}.{config.dataset}.forecasts"

    forecast_merge_sql = f"""
    MERGE `{forecasts_table}` AS target
    USING (
      WITH latest_close AS (
        SELECT
          symbol,
          close AS current_close,
          date AS run_date
        FROM `{prices_table}`
        QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) = 1
      ),
      raw_forecasts AS (
        SELECT
          symbol,
          DATE(forecast_timestamp) AS target_date,
          forecast_value AS predicted_close,
          prediction_interval_lower_bound AS prediction_lower_bound,
          prediction_interval_upper_bound AS prediction_upper_bound,
          confidence_level
        FROM AI.FORECAST(
          (
            SELECT symbol, date, close
            FROM `{prices_table}`
            WHERE date >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 365 DAY)
              AND close IS NOT NULL
          ),
          data_col => 'close',
          timestamp_col => 'date',
          model => 'TimesFM 2.5',
          id_cols => ['symbol'],
          horizon => @horizon,
          confidence_level => @confidence_level
        )
        WHERE ai_forecast_status IS NULL OR ai_forecast_status = ''
      )
      SELECT
        CONCAT(
          rf.symbol, '_',
          CAST(CURRENT_DATE('Asia/Kolkata') AS STRING), '_',
          CAST(rf.target_date AS STRING), '_TimesFM-2.5'
        ) AS forecast_id,
        rf.symbol,
        CURRENT_DATE('Asia/Kolkata') AS forecast_run_date,
        rf.target_date,
        DATE_DIFF(rf.target_date, lc.run_date, DAY) AS horizon_days,
        'TimesFM-2.5' AS model_name,
        ROUND(rf.predicted_close, 2) AS predicted_close,
        ROUND(rf.prediction_lower_bound, 2) AS prediction_lower_bound,
        ROUND(rf.prediction_upper_bound, 2) AS prediction_upper_bound,
        rf.confidence_level,
        CASE
          WHEN SAFE_DIVIDE(rf.predicted_close - lc.current_close, lc.current_close) >= 0.015 THEN 'BUY'
          WHEN SAFE_DIVIDE(rf.predicted_close - lc.current_close, lc.current_close) <= -0.015 THEN 'SELL'
          ELSE 'HOLD'
        END AS signal,
        CURRENT_TIMESTAMP() AS created_at
      FROM raw_forecasts rf
      INNER JOIN latest_close lc USING (symbol)
    ) AS source
    ON target.forecast_id = source.forecast_id
    WHEN MATCHED THEN
      UPDATE SET
        predicted_close = source.predicted_close,
        prediction_lower_bound = source.prediction_lower_bound,
        prediction_upper_bound = source.prediction_upper_bound,
        confidence_level = source.confidence_level,
        signal = source.signal,
        created_at = source.created_at
    WHEN NOT MATCHED THEN
      INSERT (
        forecast_id, symbol, forecast_run_date, target_date, horizon_days,
        model_name, predicted_close, prediction_lower_bound,
        prediction_upper_bound, confidence_level, signal, created_at
      )
      VALUES (
        source.forecast_id, source.symbol, source.forecast_run_date,
        source.target_date, source.horizon_days, source.model_name,
        source.predicted_close, source.prediction_lower_bound,
        source.prediction_upper_bound, source.confidence_level,
        source.signal, source.created_at
      );
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("horizon", "INT64", config.forecast_horizon),
            bigquery.ScalarQueryParameter(
                "confidence_level", "FLOAT64", config.confidence_level
            ),
        ]
    )

    logger.info(
        "Running TimesFM AI.FORECAST model update (horizon=%d days)...",
        config.forecast_horizon,
    )
    query_job = bq.query(forecast_merge_sql, job_config=job_config, location=config.location)
    query_job.result()

    updated = int(query_job.num_dml_affected_rows or 0)
    logger.info("Forecast refresh completed (%d forecast rows upserted).", updated)
    return updated


def run_daily_batch(config: BatchConfig | None = None) -> BatchResult:
    """Execute the full Nifty 50 daily batch pipeline and return structured metrics."""
    cfg = config or BatchConfig()
    start_monotonic = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat()
    errors: list[str] = []
    rows_fetched = 0
    rows_loaded = 0
    forecasts_generated = 0
    failed_symbols: list[str] = []

    try:
        records, failed_symbols = fetch_nifty50_data(
            symbols=cfg.symbols,
            lookback_days=cfg.lookback_days,
            max_workers=cfg.max_workers,
        )
        rows_fetched = len(records)

        if not records:
            errors.append("Zero market price records fetched across all symbols.")
        else:
            rows_loaded = load_to_bigquery(records, cfg)
            forecasts_generated = trigger_model_updates(cfg)

        failure_ratio = len(failed_symbols) / max(len(cfg.symbols), 1)
        if failure_ratio > cfg.failure_threshold_ratio:
            errors.append(
                f"Symbol failure ratio {failure_ratio:.1%} exceeded threshold "
                f"{cfg.failure_threshold_ratio:.1%}."
            )
    except Exception as exc:  # noqa: BLE001 - capture top-level errors for Cloud Scheduler exit code
        logger.exception("Fatal error in daily batch pipeline: %s", exc)
        errors.append(str(exc))

    finished_at = datetime.now(timezone.utc).isoformat()
    duration = time.monotonic() - start_monotonic
    exit_code = 1 if errors else 0

    result = BatchResult(
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=duration,
        symbols_requested=len(cfg.symbols),
        symbols_succeeded=len(cfg.symbols) - len(failed_symbols),
        symbols_failed=failed_symbols,
        rows_fetched=rows_fetched,
        rows_loaded=rows_loaded,
        forecasts_generated=forecasts_generated,
        errors=errors,
        exit_code=exit_code,
    )

    logger.info("Batch execution summary: %s", json.dumps(result.to_dict()))
    return result


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for standalone invocation."""
    parser = argparse.ArgumentParser(
        description="NiftyAI daily Nifty 50 data ingestion & BigQuery ML forecast batch."
    )
    parser.add_argument(
        "--project-id",
        default=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
        help="GCP project ID (defaults to GOOGLE_CLOUD_PROJECT env var).",
    )
    parser.add_argument(
        "--dataset",
        default=os.getenv("BQ_DATASET", "niftyai"),
        help="Target BigQuery dataset ID (default: niftyai).",
    )
    parser.add_argument(
        "--location",
        default=os.getenv("BQ_LOCATION", "asia-south1"),
        help="BigQuery dataset location (default: asia-south1).",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=90,
        help="Number of recent trading sessions to fetch and merge per symbol.",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        default=7,
        help="Forecast horizon in days for TimesFM updates (default: 7).",
    )
    parser.add_argument(
        "--symbols",
        default="",
        help="Optional comma-separated override list of NSE symbols (e.g. RELIANCE.NS,TCS.NS).",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=5,
        help="Concurrent Yahoo Finance fetch workers (default: 5).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch market data and compute indicators without writing to BigQuery.",
    )
    parser.add_argument(
        "--skip-models",
        action="store_true",
        help="Skip triggering BigQuery ML forecast updates after data load.",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("LOG_LEVEL", "INFO"),
        help="Logging level (DEBUG, INFO, WARNING, ERROR).",
    )
    parser.add_argument(
        "--json-logs",
        action="store_true",
        help="Emit single-line JSON structured logs suitable for Cloud Logging.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit code (0=success, 1=failure)."""
    args = parse_args(argv)
    configure_logging(level=args.log_level, json_logs=args.json_logs)

    symbols = (
        tuple(s.strip() for s in args.symbols.split(",") if s.strip())
        if args.symbols.strip()
        else _resolve_default_symbols()
    )

    config = BatchConfig(
        project_id=args.project_id,
        dataset=args.dataset,
        location=args.location,
        lookback_days=args.lookback_days,
        forecast_horizon=args.horizon,
        max_workers=args.max_workers,
        dry_run=args.dry_run,
        skip_models=args.skip_models,
        symbols=symbols,
    )

    result = run_daily_batch(config)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
