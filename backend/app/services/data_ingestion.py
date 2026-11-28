"""Data ingestion pipeline for NIFTY 50 Indian equities using yfinance and BigQuery."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

import numpy as np
import pandas as pd

from .bigquery_service import BigQueryService, clean_symbol_identifier
from .observability import get_logger, get_metrics, get_tracer

try:
    import yfinance as yf
except ImportError:  # pragma: no cover - handled cleanly at runtime/tests
    yf = None  # type: ignore[assignment]

try:
    from .. import config as _app_config
except (ImportError, ValueError):
    try:
        from app import config as _app_config  # type: ignore[no-redef]
    except ImportError:
        _app_config = None

logger = get_logger(__name__)

DEFAULT_NIFTY50_SYMBOLS: list[str] = [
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
    "BPCL.NS",
    "BRITANNIA.NS",
    "CIPLA.NS",
    "COALINDIA.NS",
    "DRREDDY.NS",
    "EICHERMOT.NS",
    "GRASIM.NS",
    "HCLTECH.NS",
    "HDFCBANK.NS",
    "HDFCLIFE.NS",
    "HEROMOTOCO.NS",
    "HINDALCO.NS",
    "HINDUNILVR.NS",
    "ICICIBANK.NS",
    "INDUSINDBK.NS",
    "INFY.NS",
    "ITC.NS",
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
]


def _load_nifty50_symbols() -> list[str]:
    """Load NIFTY 50 symbol list from ``config`` with complete fallback."""
    if _app_config is not None:
        raw = getattr(_app_config, "NIFTY50_SYMBOLS", None)
        if raw is None:
            settings_obj = getattr(_app_config, "settings", None)
            if settings_obj is not None:
                raw = getattr(settings_obj, "NIFTY50_SYMBOLS", None)
        if isinstance(raw, dict):
            return list(raw.keys())
        if isinstance(raw, (list, tuple, set)) and len(raw) > 0:
            return list(raw)
    return list(DEFAULT_NIFTY50_SYMBOLS)


NIFTY50_SYMBOLS: list[str] = _load_nifty50_symbols()


def _require_yfinance() -> Any:
    """Ensure yfinance is installed before performing market data calls."""
    if yf is None:
        raise RuntimeError(
            "yfinance package is required for market data ingestion. Install it with `pip install yfinance`."
        )
    return yf


def _normalize_ohlcv_dataframe(symbol: str, raw_df: pd.DataFrame) -> pd.DataFrame:
    """Standardize yfinance history output into clean OHLCV columns."""
    if raw_df is None or raw_df.empty:
        return pd.DataFrame()

    df = raw_df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [str(col[0]).strip().lower().replace(" ", "_") for col in df.columns]
    else:
        df.columns = [str(col).strip().lower().replace(" ", "_") for col in df.columns]

    if "date" not in df.columns:
        df = df.reset_index()
        first_col = str(df.columns[0]).strip().lower().replace(" ", "_")
        df = df.rename(columns={df.columns[0]: "date" if first_col in ("index", "date", "datetime") else first_col})

    if "adj_close" not in df.columns and "close" in df.columns:
        df["adj_close"] = df["close"]

    dt_series = pd.to_datetime(df["date"], errors="coerce")
    if getattr(dt_series.dt, "tz", None) is not None:
        dt_series = dt_series.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["date"] = dt_series.dt.date
    df["symbol"] = symbol

    for col in ("open", "high", "low", "close", "adj_close"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
        else:
            df[col] = np.nan

    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).astype("int64")
    else:
        df["volume"] = 0

    df = df.dropna(subset=["date"]).sort_values("date").drop_duplicates(subset=["date"], keep="last")
    columns = ["symbol", "date", "open", "high", "low", "close", "adj_close", "volume"]
    return df[columns].reset_index(drop=True)


class DataIngestionService:
    """Service orchestrating historical/daily market data ingestion, validation, and ML retraining."""

    def __init__(
        self,
        bigquery_service: Optional[BigQueryService] = None,
        symbols: Optional[list[str]] = None,
        max_concurrency: int = 5,
        retrain_interval_days: int = 7,
        forecast_horizon: int = 84,
    ) -> None:
        """Initialize the data ingestion pipeline.

        Args:
            bigquery_service: BigQueryService instance used for persistence and model management.
            symbols: List of stock symbols to ingest. Defaults to ``NIFTY50_SYMBOLS``.
            max_concurrency: Maximum concurrent yfinance requests during batch ingestion.
            retrain_interval_days: Age threshold (days) after which BigQuery ML models retrain.
            forecast_horizon: Forecast horizon (periods) generated after retraining.
        """
        self.bigquery_service = bigquery_service or BigQueryService()
        self.symbols: list[str] = list(symbols) if symbols is not None else _load_nifty50_symbols()
        self.max_concurrency = max(1, int(max_concurrency))
        self.retrain_interval_days = max(1, int(retrain_interval_days))
        self.forecast_horizon = max(1, int(forecast_horizon))
        self._tracer = get_tracer(__name__)

    async def fetch_stock_data(self, symbol: str, period: str = "1y") -> pd.DataFrame:
        """Fetch historical OHLCV market data for a single NSE/BSE symbol via yfinance."""
        yfinance_mod = _require_yfinance()

        def _download() -> pd.DataFrame:
            ticker = yfinance_mod.Ticker(symbol)
            history = ticker.history(period=period, auto_adjust=False)
            return _normalize_ohlcv_dataframe(symbol, history)

        with self._tracer.start_as_current_span("ingestion.fetch_stock_data") as span:
            span.set_attribute("stock.symbol", symbol)
            span.set_attribute("stock.period", period)
            try:
                df = await asyncio.to_thread(_download)
                span.set_attribute("stock.rows", len(df))
                if df.empty:
                    logger.warning("Empty yfinance response for %s (period=%s)", symbol, period)
                return df
            except Exception as exc:
                span.record_exception(exc)
                logger.error("Failed fetching yfinance data for %s: %s", symbol, exc)
                raise

    async def fetch_all_nifty50(self, period: str = "1y") -> dict[str, pd.DataFrame]:
        """Batch fetch historical OHLCV data for all configured NIFTY 50 symbols."""
        semaphore = asyncio.Semaphore(self.max_concurrency)
        results: dict[str, pd.DataFrame] = {}

        async def _fetch_one(symbol: str) -> tuple[str, Optional[pd.DataFrame], Optional[str]]:
            async with semaphore:
                try:
                    df = await self.fetch_stock_data(symbol, period=period)
                    return symbol, df, None
                except Exception as exc:
                    return symbol, None, str(exc)

        with self._tracer.start_as_current_span("ingestion.fetch_all_nifty50") as span:
            span.set_attribute("stock.count", len(self.symbols))
            span.set_attribute("stock.period", period)
            outcomes = await asyncio.gather(*(_fetch_one(sym) for sym in self.symbols))
            for symbol, df, err in outcomes:
                if err is None and df is not None:
                    results[symbol] = df
                else:
                    logger.warning("Batch fetch skipped %s due to error: %s", symbol, err)
            return results

    def validate_data(
        self,
        symbol: str,
        df: pd.DataFrame,
        outlier_return_threshold: float = 0.40,
    ) -> tuple[pd.DataFrame, list[str]]:
        """Validate OHLCV data for nulls, structural anomalies, and extreme return outliers.

        Returns:
            Tuple of ``(cleaned_dataframe, warning_messages)``.
        """
        warnings: list[str] = []
        if df is None or df.empty:
            return pd.DataFrame(), [f"{symbol}: empty dataset"]

        work = df.copy()
        initial_rows = len(work)

        # 1. Check and drop rows with missing date or close price
        null_close_count = int(work["close"].isna().sum()) if "close" in work.columns else initial_rows
        null_date_count = int(work["date"].isna().sum()) if "date" in work.columns else initial_rows
        if null_close_count > 0 or null_date_count > 0:
            warnings.append(
                f"{symbol}: dropped rows with nulls (date={null_date_count}, close={null_close_count})"
            )
            work = work.dropna(subset=["date", "close"])

        if work.empty:
            return work, warnings

        # Fill missing OHLC values with close where safe
        for col in ("open", "high", "low", "adj_close"):
            if col not in work.columns:
                work[col] = work["close"]
            elif work[col].isna().any():
                null_cnt = int(work[col].isna().sum())
                warnings.append(f"{symbol}: filled {null_cnt} null values in '{col}' using 'close'")
                work[col] = work[col].fillna(work["close"])

        if "volume" not in work.columns:
            work["volume"] = 0
        elif work["volume"].isna().any():
            work["volume"] = work["volume"].fillna(0)

        # 2. Check non-positive prices, negative volume, or inverted high/low bounds
        invalid_price_mask = (
            (work["close"] <= 0)
            | (work["open"] <= 0)
            | (work["high"] <= 0)
            | (work["low"] <= 0)
            | (work["high"] < work["low"])
            | (work["volume"] < 0)
        )
        invalid_count = int(invalid_price_mask.sum())
        if invalid_count > 0:
            warnings.append(
                f"{symbol}: removed {invalid_count} invalid OHLCV rows (non-positive price, negative volume, or high < low)"
            )
            work = work.loc[~invalid_price_mask].copy()

        if work.empty:
            return work, warnings

        # 3. Detect extreme single-session return outliers
        work = work.sort_values("date").reset_index(drop=True)
        if len(work) >= 2:
            pct_changes = work["close"].pct_change().abs()
            extreme_mask = pct_changes > outlier_return_threshold
            if extreme_mask.any():
                flagged_dates = [
                    str(d) for d in work.loc[extreme_mask, "date"].tolist()
                ]
                warnings.append(
                    f"{symbol}: detected {len(flagged_dates)} extreme daily move(s) > "
                    f"{outlier_return_threshold * 100:.0f}% on {', '.join(flagged_dates[:5])}"
                )

        # 4. Modified z-score outlier check on close prices for longer series
        if len(work) >= 20:
            median_price = float(work["close"].median())
            mad = float((work["close"] - median_price).abs().median())
            if mad > 0:
                modified_z = 0.6745 * (work["close"] - median_price).abs() / mad
                z_outliers = int((modified_z > 8.0).sum())
                if z_outliers > 0:
                    warnings.append(
                        f"{symbol}: flagged {z_outliers} statistical price outlier(s) (modified z > 8.0)"
                    )

        return work, warnings

    async def ingest_daily(self) -> dict[str, Any]:
        """Run the daily NIFTY 50 batch ingestion, model staleness check, retraining, and forecasting."""
        started_at = datetime.now(timezone.utc)
        summary: dict[str, Any] = {
            "pipeline": "daily_ingestion",
            "status": "success",
            "started_at": started_at.isoformat(),
            "total_symbols": len(self.symbols),
            "fetched_count": 0,
            "loaded_count": 0,
            "rows_stored": 0,
            "retrained_models": [],
            "forecasts_generated": [],
            "validation_warnings": [],
            "errors": [],
        }
        app_metrics = get_metrics()

        with self._tracer.start_as_current_span("ingestion.ingest_daily") as span:
            try:
                await self.bigquery_service.setup_tables()
                fetched_map = await self.fetch_all_nifty50(period="1d")
                summary["fetched_count"] = len(fetched_map)

                for symbol in self.symbols:
                    raw_df = fetched_map.get(symbol)
                    if raw_df is None or raw_df.empty:
                        summary["errors"].append(f"{symbol}: no data returned")
                        continue

                    try:
                        clean_df, val_warnings = self.validate_data(symbol, raw_df)
                        summary["validation_warnings"].extend(val_warnings)
                        if clean_df.empty:
                            summary["errors"].append(f"{symbol}: all rows failed validation")
                            continue

                        stored = await self.bigquery_service.store_prices(symbol, clean_df)
                        summary["loaded_count"] += 1
                        summary["rows_stored"] += stored

                        model_name = f"timesfm_{clean_symbol_identifier(symbol)}"
                        model_age_days = await self.bigquery_service.get_model_age_days(model_name)
                        needs_retrain = (
                            model_age_days is None or model_age_days > self.retrain_interval_days
                        )

                        if needs_retrain:
                            await self.bigquery_service.create_timesfm_model(symbol)
                            summary["retrained_models"].append(symbol)

                            forecast_rows = await self.bigquery_service.run_forecast(
                                symbol, horizon=self.forecast_horizon
                            )
                            await self.bigquery_service.store_forecast(symbol, forecast_rows)
                            summary["forecasts_generated"].append(symbol)
                    except Exception as exc:
                        logger.error("Daily ingestion failed for %s: %s", symbol, exc)
                        summary["errors"].append(f"{symbol}: {exc}")

                if summary["errors"] and summary["loaded_count"] == 0:
                    summary["status"] = "failed"
                elif summary["errors"]:
                    summary["status"] = "partial_success"

                completed_at = datetime.now(timezone.utc)
                summary["completed_at"] = completed_at.isoformat()
                summary["duration_seconds"] = round(
                    (completed_at - started_at).total_seconds(), 3
                )
                span.set_attribute("ingestion.loaded_count", summary["loaded_count"])
                span.set_attribute("ingestion.retrained_count", len(summary["retrained_models"]))

                try:
                    app_metrics.ingestion_runs.add(1, {"pipeline": "daily", "status": summary["status"]})
                    app_metrics.ingestion_stocks_processed.add(
                        summary["loaded_count"], {"pipeline": "daily"}
                    )
                except Exception:
                    pass

                logger.info(
                    "Daily ingestion finished: status=%s loaded=%d/%d retrained=%d",
                    summary["status"],
                    summary["loaded_count"],
                    summary["total_symbols"],
                    len(summary["retrained_models"]),
                )
                return summary
            except Exception as exc:
                span.record_exception(exc)
                logger.error("Daily ingestion pipeline failed critically: %s", exc)
                raise

    async def full_historical_load(
        self,
        period: str = "2y",
        train_models: bool = True,
    ) -> dict[str, Any]:
        """Perform an initial 2-year historical load for all NIFTY 50 symbols into BigQuery."""
        started_at = datetime.now(timezone.utc)
        summary: dict[str, Any] = {
            "pipeline": "full_historical_load",
            "period": period,
            "status": "success",
            "started_at": started_at.isoformat(),
            "total_symbols": len(self.symbols),
            "fetched_count": 0,
            "loaded_count": 0,
            "rows_stored": 0,
            "models_trained": [],
            "forecasts_generated": [],
            "validation_warnings": [],
            "errors": [],
        }
        app_metrics = get_metrics()

        with self._tracer.start_as_current_span("ingestion.full_historical_load") as span:
            try:
                await self.bigquery_service.setup_tables()
                fetched_map = await self.fetch_all_nifty50(period=period)
                summary["fetched_count"] = len(fetched_map)

                for symbol in self.symbols:
                    raw_df = fetched_map.get(symbol)
                    if raw_df is None or raw_df.empty:
                        summary["errors"].append(f"{symbol}: no historical data returned")
                        continue

                    try:
                        clean_df, val_warnings = self.validate_data(symbol, raw_df)
                        summary["validation_warnings"].extend(val_warnings)
                        if clean_df.empty:
                            summary["errors"].append(f"{symbol}: no valid historical rows")
                            continue

                        stored = await self.bigquery_service.store_prices(symbol, clean_df)
                        summary["loaded_count"] += 1
                        summary["rows_stored"] += stored

                        if train_models and len(clean_df) >= 30:
                            await self.bigquery_service.create_timesfm_model(symbol)
                            summary["models_trained"].append(symbol)
                            forecast_rows = await self.bigquery_service.run_forecast(
                                symbol, horizon=self.forecast_horizon
                            )
                            await self.bigquery_service.store_forecast(symbol, forecast_rows)
                            summary["forecasts_generated"].append(symbol)
                    except Exception as exc:
                        logger.error("Historical load failed for %s: %s", symbol, exc)
                        summary["errors"].append(f"{symbol}: {exc}")

                if summary["errors"] and summary["loaded_count"] == 0:
                    summary["status"] = "failed"
                elif summary["errors"]:
                    summary["status"] = "partial_success"

                completed_at = datetime.now(timezone.utc)
                summary["completed_at"] = completed_at.isoformat()
                summary["duration_seconds"] = round(
                    (completed_at - started_at).total_seconds(), 3
                )
                span.set_attribute("ingestion.loaded_count", summary["loaded_count"])
                span.set_attribute("ingestion.rows_stored", summary["rows_stored"])

                try:
                    app_metrics.ingestion_runs.add(
                        1, {"pipeline": "historical", "status": summary["status"]}
                    )
                    app_metrics.ingestion_stocks_processed.add(
                        summary["loaded_count"], {"pipeline": "historical"}
                    )
                except Exception:
                    pass

                logger.info(
                    "Historical load complete: status=%s loaded=%d/%d rows=%d",
                    summary["status"],
                    summary["loaded_count"],
                    summary["total_symbols"],
                    summary["rows_stored"],
                )
                return summary
            except Exception as exc:
                span.record_exception(exc)
                logger.error("Full historical load failed critically: %s", exc)
                raise

    def get_live_price(self, symbol: str) -> dict[str, Any]:
        """Fetch near-real-time quote details for ``symbol`` synchronously from yfinance."""
        yfinance_mod = _require_yfinance()

        with self._tracer.start_as_current_span("ingestion.get_live_price") as span:
            span.set_attribute("stock.symbol", symbol)
            try:
                ticker = yfinance_mod.Ticker(symbol)
                fast_info = getattr(ticker, "fast_info", None)

                def _read_attr(obj: Any, *keys: str) -> Any:
                    if obj is None:
                        return None
                    for key in keys:
                        if isinstance(obj, dict) and key in obj and obj[key] is not None:
                            return obj[key]
                        val = getattr(obj, key, None)
                        if val is not None:
                            return val
                    return None

                price = _read_attr(fast_info, "last_price", "lastPrice", "regularMarketPrice")
                prev_close = _read_attr(
                    fast_info, "previous_close", "previousClose", "regularMarketPreviousClose"
                )
                day_open = _read_attr(fast_info, "open", "regularMarketOpen")
                day_high = _read_attr(fast_info, "day_high", "dayHigh", "regularMarketDayHigh")
                day_low = _read_attr(fast_info, "day_low", "dayLow", "regularMarketDayLow")
                volume = _read_attr(fast_info, "last_volume", "lastVolume", "regularMarketVolume")
                currency = _read_attr(fast_info, "currency") or "INR"

                if price is None:
                    recent = ticker.history(period="5d", auto_adjust=False)
                    if recent is None or recent.empty:
                        raise ValueError(f"No live price data available for {symbol}")
                    latest = recent.iloc[-1]
                    price = float(latest["Close"])
                    day_open = float(latest["Open"])
                    day_high = float(latest["High"])
                    day_low = float(latest["Low"])
                    volume = int(latest["Volume"])
                    if prev_close is None and len(recent) >= 2:
                        prev_close = float(recent.iloc[-2]["Close"])

                price_f = float(price)
                prev_f = float(prev_close) if prev_close is not None else None
                change = round(price_f - prev_f, 4) if prev_f is not None else None
                change_pct = (
                    round(((price_f - prev_f) / prev_f) * 100.0, 4)
                    if prev_f not in (None, 0.0)
                    else None
                )

                return {
                    "symbol": symbol,
                    "price": round(price_f, 4),
                    "previous_close": round(prev_f, 4) if prev_f is not None else None,
                    "change": change,
                    "change_percent": change_pct,
                    "open": round(float(day_open), 4) if day_open is not None else None,
                    "high": round(float(day_high), 4) if day_high is not None else None,
                    "low": round(float(day_low), 4) if day_low is not None else None,
                    "volume": int(volume) if volume is not None else None,
                    "currency": str(currency),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            except Exception as exc:
                span.record_exception(exc)
                logger.error("Failed fetching live price for %s: %s", symbol, exc)
                raise
