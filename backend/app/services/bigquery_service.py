"""Google BigQuery & BigQuery ML service for Indian stock prices, fundamentals, sentiment, and forecasts."""

from __future__ import annotations

import asyncio
import os
import re
import threading
import time
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

import pandas as pd
from google.api_core.exceptions import GoogleAPIError, NotFound
from google.cloud import bigquery

from .observability import get_logger, get_metrics, get_tracer

try:
    from .. import config as _app_config
except (ImportError, ValueError):
    try:
        from app import config as _app_config  # type: ignore[no-redef]
    except ImportError:
        _app_config = None

logger = get_logger(__name__)


def _resolve_bq_setting(*names: str, default: Optional[str] = None) -> Optional[str]:
    """Resolve a BigQuery configuration value from app config or environment variables."""
    if _app_config is not None:
        settings_obj = getattr(_app_config, "settings", None)
        for name in names:
            if settings_obj is not None:
                val = getattr(settings_obj, name, None)
                if val:
                    return str(val)
            val = getattr(_app_config, name, None)
            if val:
                return str(val)
    for name in names:
        env_val = os.getenv(name)
        if env_val:
            return env_val
    return default


def clean_symbol_identifier(symbol: str) -> str:
    """Convert an exchange symbol (e.g. ``RELIANCE.NS``, ``BAJAJ-AUTO.NS``) into a valid BigQuery identifier."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", symbol.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_").lower()
    if not cleaned:
        raise ValueError(f"Invalid symbol identifier: {symbol!r}")
    if cleaned[0].isdigit():
        cleaned = f"s_{cleaned}"
    return cleaned


def _to_iso_date(value: Any) -> str:
    """Normalize a date/timestamp/string value into an ISO-8601 ``YYYY-MM-DD`` string."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, pd.Timestamp):
        return value.date().isoformat()
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return pd.to_datetime(text).date().isoformat()


def _safe_float(value: Any) -> Optional[float]:
    """Convert numeric BigQuery values to Python float, preserving None/NaN as None."""
    if value is None or pd.isna(value):
        return None
    return float(value)


class BigQueryService:
    """Service managing BigQuery datasets, tables, data ingestion, and BigQuery ML TimesFM forecasts."""

    def __init__(
        self,
        project_id: Optional[str] = None,
        dataset_id: Optional[str] = None,
        location: Optional[str] = None,
    ) -> None:
        """Initialize BigQueryService configuration and lazy client state.

        Args:
            project_id: GCP project ID. Falls back to config or ``GCP_PROJECT_ID``.
            dataset_id: BigQuery dataset ID. Falls back to config or ``trading_app``.
            location: BigQuery geographic location. Defaults to ``asia-south1``.
        """
        self.project_id: Optional[str] = project_id or _resolve_bq_setting(
            "GCP_PROJECT_ID", "gcp_project_id", "GOOGLE_CLOUD_PROJECT", "PROJECT_ID"
        )
        self.dataset_id: str = (
            dataset_id
            or _resolve_bq_setting(
                "BQ_DATASET",
                "bq_dataset",
                "BQ_DATASET_ID",
                "bq_dataset_id",
                "BIGQUERY_DATASET",
                "bigquery_dataset",
                default="trading_app",
            )
            or "trading_app"
        )
        self.location: str = (
            location
            or _resolve_bq_setting(
                "BQ_LOCATION",
                "bq_location",
                "BIGQUERY_LOCATION",
                "bigquery_location",
                default="asia-south1",
            )
            or "asia-south1"
        )
        self._client: Optional[bigquery.Client] = None
        self._client_lock = threading.Lock()
        self._tracer = get_tracer(__name__)

    @property
    def client(self) -> bigquery.Client:
        """Return a lazily initialized, thread-safe ``bigquery.Client`` instance."""
        return self.get_client()

    def get_client(self) -> bigquery.Client:
        """Create (if needed) and return the managed BigQuery client."""
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    self._client = bigquery.Client(
                        project=self.project_id,
                        location=self.location,
                    )
                    if not self.project_id and self._client.project:
                        self.project_id = self._client.project
                    logger.info(
                        "Initialized BigQuery client",
                        extra={
                            "project_id": self.project_id,
                            "dataset_id": self.dataset_id,
                            "location": self.location,
                        },
                    )
        return self._client

    def close(self) -> None:
        """Close the underlying BigQuery HTTP session and reset client reference."""
        with self._client_lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception as exc:  # pragma: no cover
                    logger.warning("Error closing BigQuery client: %s", exc)
                finally:
                    self._client = None

    def _require_project_id(self) -> str:
        """Return resolved project_id, ensuring client initialization if needed."""
        if not self.project_id:
            _ = self.get_client()
        if not self.project_id:
            raise ValueError(
                "GCP project_id is not configured. Provide project_id or set GCP_PROJECT_ID."
            )
        return self.project_id

    def _table_ref(self, table_name: str) -> str:
        project = self._require_project_id()
        return f"{project}.{self.dataset_id}.{table_name}"

    def _model_ref(self, model_name: str) -> str:
        project = self._require_project_id()
        return f"{project}.{self.dataset_id}.{model_name}"

    def execute_query_sync(
        self,
        sql: str,
        params: Optional[list[bigquery.ScalarQueryParameter]] = None,
        operation: str = "query",
    ) -> list[dict[str, Any]]:
        """Execute a parameterized BigQuery SQL query synchronously with tracing and metrics."""
        start = time.perf_counter()
        app_metrics = get_metrics()
        with self._tracer.start_as_current_span(f"bigquery.{operation}") as span:
            span.set_attribute("db.system", "bigquery")
            span.set_attribute("db.operation", operation)
            try:
                job_config = bigquery.QueryJobConfig(
                    query_parameters=params or [],
                )
                query_job = self.get_client().query(
                    sql,
                    job_config=job_config,
                    location=self.location,
                )
                result = query_job.result()
                rows = [dict(row.items()) for row in result]
                span.set_attribute("db.rows_returned", len(rows))
                return rows
            except GoogleAPIError as exc:
                span.record_exception(exc)
                logger.error(
                    "BigQuery operation %s failed: %s",
                    operation,
                    exc,
                    extra={"operation": operation},
                )
                raise
            finally:
                duration_ms = (time.perf_counter() - start) * 1000.0
                attrs = {"operation": operation}
                try:
                    app_metrics.bigquery_queries.add(1, attrs)
                    app_metrics.bigquery_duration_ms.record(duration_ms, attrs)
                except Exception:
                    pass

    async def execute_query(
        self,
        sql: str,
        params: Optional[list[bigquery.ScalarQueryParameter]] = None,
        operation: str = "query",
    ) -> list[dict[str, Any]]:
        """Run a parameterized BigQuery SQL query asynchronously via worker thread."""
        return await asyncio.to_thread(self.execute_query_sync, sql, params, operation)

    async def setup_dataset(self) -> bigquery.Dataset:
        """Create the BigQuery dataset if it does not already exist."""

        def _create_dataset() -> bigquery.Dataset:
            project = self._require_project_id()
            dataset_ref = f"{project}.{self.dataset_id}"
            dataset = bigquery.Dataset(dataset_ref)
            dataset.location = self.location
            dataset.description = (
                "Indian Stock Market Trading App dataset for prices, fundamentals, sentiment, and ML forecasts."
            )
            created = self.get_client().create_dataset(dataset, exists_ok=True)
            logger.info("Dataset ready: %s (location=%s)", dataset_ref, self.location)
            return created

        with self._tracer.start_as_current_span("bigquery.setup_dataset"):
            try:
                return await asyncio.to_thread(_create_dataset)
            except GoogleAPIError as exc:
                logger.error("Failed to create BigQuery dataset %s: %s", self.dataset_id, exc)
                raise

    async def setup_tables(self) -> dict[str, bigquery.Table]:
        """Ensure dataset exists and create all required application BigQuery tables."""
        await self.setup_dataset()

        table_definitions: dict[str, tuple[list[bigquery.SchemaField], str]] = {
            "stock_prices": (
                [
                    bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                    bigquery.SchemaField("date", "DATE", mode="REQUIRED"),
                    bigquery.SchemaField("open", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("high", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("low", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("close", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("adj_close", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("volume", "INT64", mode="NULLABLE"),
                ],
                "date",
            ),
            "stock_fundamentals": (
                [
                    bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                    bigquery.SchemaField("date", "DATE", mode="REQUIRED"),
                    bigquery.SchemaField("pe_ratio", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("eps", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("market_cap", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("dividend_yield", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("fifty_two_week_high", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("fifty_two_week_low", "FLOAT64", mode="NULLABLE"),
                ],
                "date",
            ),
            "sentiment_scores": (
                [
                    bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                    bigquery.SchemaField("date", "DATE", mode="REQUIRED"),
                    bigquery.SchemaField("score", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("source", "STRING", mode="NULLABLE"),
                    bigquery.SchemaField("headline", "STRING", mode="NULLABLE"),
                ],
                "date",
            ),
            "forecasts": (
                [
                    bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                    bigquery.SchemaField("forecast_date", "DATE", mode="REQUIRED"),
                    bigquery.SchemaField("generated_at", "TIMESTAMP", mode="REQUIRED"),
                    bigquery.SchemaField("predicted_close", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("lower_bound_80", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("upper_bound_80", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("lower_bound_95", "FLOAT64", mode="NULLABLE"),
                    bigquery.SchemaField("upper_bound_95", "FLOAT64", mode="NULLABLE"),
                ],
                "forecast_date",
            ),
        }

        def _create_tables() -> dict[str, bigquery.Table]:
            client = self.get_client()
            created_tables: dict[str, bigquery.Table] = {}
            for table_name, (schema, partition_field) in table_definitions.items():
                table_id = self._table_ref(table_name)
                table = bigquery.Table(table_id, schema=schema)
                table.time_partitioning = bigquery.TimePartitioning(
                    type_=bigquery.TimePartitioningType.DAY,
                    field=partition_field,
                )
                table.clustering_fields = ["symbol"]
                created_tables[table_name] = client.create_table(table, exists_ok=True)
                logger.info("Table ready: %s", table_id)
            return created_tables

        with self._tracer.start_as_current_span("bigquery.setup_tables"):
            try:
                return await asyncio.to_thread(_create_tables)
            except GoogleAPIError as exc:
                logger.error("Failed to create BigQuery tables: %s", exc)
                raise

    async def create_timesfm_model(self, symbol: str) -> dict[str, Any]:
        """Create or replace a BigQuery ML TIME_SERIES model with Indian holidays for ``symbol``."""
        project = self._require_project_id()
        symbol_clean = clean_symbol_identifier(symbol)
        model_id = f"{project}.{self.dataset_id}.timesfm_{symbol_clean}"
        prices_table = f"{project}.{self.dataset_id}.stock_prices"

        sql = f"""
        CREATE OR REPLACE MODEL `{model_id}`
        OPTIONS(
          MODEL_TYPE='ARIMA_PLUS',
          TIME_SERIES_TIMESTAMP_COL='date',
          TIME_SERIES_DATA_COL='close',
          TIME_SERIES_ID_COL='symbol',
          HOLIDAY_REGION='IN'
        ) AS
        SELECT date, close, symbol
        FROM `{prices_table}`
        WHERE symbol = @symbol
        ORDER BY date
        """
        params = [bigquery.ScalarQueryParameter("symbol", "STRING", symbol)]

        logger.info("Training BigQuery ML time series model %s for %s", model_id, symbol)
        await self.execute_query(sql, params=params, operation="create_timesfm_model")
        return {
            "symbol": symbol,
            "model_id": model_id,
            "status": "created",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    async def run_forecast(self, symbol: str, horizon: int = 84) -> list[dict[str, Any]]:
        """Run ML.FORECAST at 80% and 95% confidence intervals and merge results.

        Args:
            symbol: Stock ticker symbol (e.g. ``RELIANCE.NS``).
            horizon: Number of future trading periods to forecast.

        Returns:
            Chronologically sorted list of forecast dictionaries containing predicted close
            and 80% / 95% prediction interval bounds.
        """
        if not isinstance(horizon, int) or horizon <= 0 or horizon > 3650:
            raise ValueError(f"horizon must be an integer between 1 and 3650, got {horizon!r}")

        project = self._require_project_id()
        prices_table = f"{project}.{self.dataset_id}.stock_prices"
        params = [bigquery.ScalarQueryParameter("symbol", "STRING", symbol)]

        sql_80 = f"""
        SELECT *
        FROM AI.FORECAST(
          (
            SELECT TIMESTAMP(date) AS date, close
            FROM `{prices_table}`
            WHERE symbol = @symbol
            ORDER BY date
          ),
          data_col => 'close',
          timestamp_col => 'date',
          horizon => {horizon},
          confidence_level => 0.8
        )
        ORDER BY forecast_timestamp
        """
        sql_95 = f"""
        SELECT *
        FROM AI.FORECAST(
          (
            SELECT TIMESTAMP(date) AS date, close
            FROM `{prices_table}`
            WHERE symbol = @symbol
            ORDER BY date
          ),
          data_col => 'close',
          timestamp_col => 'date',
          horizon => {horizon},
          confidence_level => 0.95
        )
        ORDER BY forecast_timestamp
        """

        rows_80, rows_95 = await asyncio.gather(
            self.execute_query(sql_80, params=params, operation="run_forecast_80"),
            self.execute_query(sql_95, params=params, operation="run_forecast_95"),
        )

        generated_at = datetime.now(timezone.utc).isoformat()
        merged: dict[str, dict[str, Any]] = {}

        def _extract_bounds(row: dict[str, Any]) -> tuple[Optional[float], Optional[float]]:
            lower = row.get("prediction_interval_lower_bound")
            if lower is None:
                lower = row.get("confidence_interval_lower_bound")
            upper = row.get("prediction_interval_upper_bound")
            if upper is None:
                upper = row.get("confidence_interval_upper_bound")
            return _safe_float(lower), _safe_float(upper)

        for row in rows_80:
            ts = row.get("forecast_timestamp") or row.get("forecast_date")
            if ts is None:
                continue
            f_date = _to_iso_date(ts)
            lower_80, upper_80 = _extract_bounds(row)
            merged[f_date] = {
                "symbol": str(row.get("symbol") or symbol),
                "forecast_date": f_date,
                "generated_at": generated_at,
                "predicted_close": _safe_float(row.get("forecast_value")),
                "lower_bound_80": lower_80,
                "upper_bound_80": upper_80,
                "lower_bound_95": None,
                "upper_bound_95": None,
                "standard_error": _safe_float(row.get("standard_error")),
            }

        for row in rows_95:
            ts = row.get("forecast_timestamp") or row.get("forecast_date")
            if ts is None:
                continue
            f_date = _to_iso_date(ts)
            lower_95, upper_95 = _extract_bounds(row)
            entry = merged.setdefault(
                f_date,
                {
                    "symbol": str(row.get("symbol") or symbol),
                    "forecast_date": f_date,
                    "generated_at": generated_at,
                    "predicted_close": _safe_float(row.get("forecast_value")),
                    "lower_bound_80": None,
                    "upper_bound_80": None,
                    "lower_bound_95": None,
                    "upper_bound_95": None,
                    "standard_error": _safe_float(row.get("standard_error")),
                },
            )
            entry["lower_bound_95"] = lower_95
            entry["upper_bound_95"] = upper_95
            if entry["predicted_close"] is None:
                entry["predicted_close"] = _safe_float(row.get("forecast_value"))

        results = sorted(merged.values(), key=lambda item: item["forecast_date"])
        try:
            get_metrics().ml_forecasts.add(1, {"symbol": symbol})
        except Exception:
            pass
        logger.info(
            "Generated %d forecast points for %s (horizon=%d)",
            len(results),
            symbol,
            horizon,
        )
        return results

    def _prepare_prices_dataframe(self, symbol: str, df: pd.DataFrame) -> pd.DataFrame:
        """Normalize an OHLCV DataFrame to match ``stock_prices`` BigQuery schema."""
        if df is None or df.empty:
            return pd.DataFrame()

        work = df.copy()
        if isinstance(work.columns, pd.MultiIndex):
            work.columns = [
                str(col[0]).strip().lower().replace(" ", "_") for col in work.columns
            ]
        else:
            work.columns = [str(col).strip().lower().replace(" ", "_") for col in work.columns]

        if "date" not in work.columns:
            for alt in ("datetime", "timestamp"):
                if alt in work.columns:
                    work = work.rename(columns={alt: "date"})
                    break

        if "date" not in work.columns:
            if isinstance(work.index, pd.DatetimeIndex) or work.index.name in ("Date", "date"):
                work = work.reset_index()
                first_col = str(work.columns[0]).strip().lower().replace(" ", "_")
                work = work.rename(
                    columns={
                        work.columns[0]: "date"
                        if first_col in ("index", "date", "datetime")
                        else first_col
                    }
                )

        if "date" not in work.columns:
            raise ValueError("DataFrame must include a 'date' column or DatetimeIndex.")

        if "adj_close" not in work.columns and "close" in work.columns:
            work["adj_close"] = work["close"]

        work["symbol"] = symbol
        dt_series = pd.to_datetime(work["date"], errors="coerce")
        if getattr(dt_series.dt, "tz", None) is not None:
            dt_series = dt_series.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
        work["date"] = dt_series.dt.date

        for col in ("open", "high", "low", "close", "adj_close"):
            if col not in work.columns:
                work[col] = pd.NA
            work[col] = pd.to_numeric(work[col], errors="coerce").astype("float64")

        if "volume" not in work.columns:
            work["volume"] = pd.NA
        work["volume"] = pd.to_numeric(work["volume"], errors="coerce").round().astype("Int64")

        work = work.dropna(subset=["date", "close"])
        work = work.drop_duplicates(subset=["symbol", "date"], keep="last")
        work = work.sort_values("date")

        columns = ["symbol", "date", "open", "high", "low", "close", "adj_close", "volume"]
        return work[columns].reset_index(drop=True)

    async def store_prices(self, symbol: str, df: pd.DataFrame) -> int:
        """Upsert OHLCV price rows for ``symbol`` into ``stock_prices``."""
        prepared = self._prepare_prices_dataframe(symbol, df)
        if prepared.empty:
            logger.info("No valid price rows to store for %s", symbol)
            return 0

        def _upsert_prices() -> int:
            client = self.get_client()
            target_table = self._table_ref("stock_prices")
            staging_table = self._table_ref(f"_staging_prices_{uuid.uuid4().hex[:12]}")
            schema = [
                bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                bigquery.SchemaField("date", "DATE", mode="REQUIRED"),
                bigquery.SchemaField("open", "FLOAT64"),
                bigquery.SchemaField("high", "FLOAT64"),
                bigquery.SchemaField("low", "FLOAT64"),
                bigquery.SchemaField("close", "FLOAT64"),
                bigquery.SchemaField("adj_close", "FLOAT64"),
                bigquery.SchemaField("volume", "INT64"),
            ]
            job_config = bigquery.LoadJobConfig(
                schema=schema,
                write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            )
            try:
                load_job = client.load_table_from_dataframe(
                    prepared,
                    staging_table,
                    job_config=job_config,
                    location=self.location,
                )
                load_job.result()

                merge_sql = f"""
                MERGE `{target_table}` T
                USING `{staging_table}` S
                ON T.symbol = S.symbol AND T.date = S.date
                WHEN MATCHED THEN
                  UPDATE SET
                    open = S.open,
                    high = S.high,
                    low = S.low,
                    close = S.close,
                    adj_close = S.adj_close,
                    volume = S.volume
                WHEN NOT MATCHED THEN
                  INSERT (symbol, date, open, high, low, close, adj_close, volume)
                  VALUES (S.symbol, S.date, S.open, S.high, S.low, S.close, S.adj_close, S.volume)
                """
                merge_job = client.query(merge_sql, location=self.location)
                merge_job.result()
                return len(prepared)
            finally:
                client.delete_table(staging_table, not_found_ok=True)

        with self._tracer.start_as_current_span("bigquery.store_prices") as span:
            span.set_attribute("stock.symbol", symbol)
            span.set_attribute("stock.rows", len(prepared))
            try:
                count = await asyncio.to_thread(_upsert_prices)
                logger.info("Stored %d price rows for %s", count, symbol)
                return count
            except GoogleAPIError as exc:
                logger.error("Failed storing prices for %s: %s", symbol, exc)
                raise

    async def store_forecast(self, symbol: str, forecast_data: list[dict[str, Any]]) -> int:
        """Persist merged forecast predictions into the ``forecasts`` BigQuery table."""
        if not forecast_data:
            logger.info("No forecast rows to store for %s", symbol)
            return 0

        now_ts = datetime.now(timezone.utc)
        normalized_rows: list[dict[str, Any]] = []
        for item in forecast_data:
            f_date_raw = item.get("forecast_date")
            if f_date_raw is None:
                continue
            gen_raw = item.get("generated_at")
            if gen_raw is None:
                gen_ts = now_ts
            elif isinstance(gen_raw, datetime):
                gen_ts = gen_raw if gen_raw.tzinfo else gen_raw.replace(tzinfo=timezone.utc)
            else:
                gen_ts = pd.to_datetime(gen_raw, utc=True).to_pydatetime()

            normalized_rows.append(
                {
                    "symbol": str(item.get("symbol") or symbol),
                    "forecast_date": pd.to_datetime(_to_iso_date(f_date_raw)).date(),
                    "generated_at": gen_ts,
                    "predicted_close": _safe_float(item.get("predicted_close")),
                    "lower_bound_80": _safe_float(item.get("lower_bound_80")),
                    "upper_bound_80": _safe_float(item.get("upper_bound_80")),
                    "lower_bound_95": _safe_float(item.get("lower_bound_95")),
                    "upper_bound_95": _safe_float(item.get("upper_bound_95")),
                }
            )

        if not normalized_rows:
            return 0

        forecast_df = pd.DataFrame(normalized_rows)

        def _append_forecasts() -> int:
            client = self.get_client()
            table_id = self._table_ref("forecasts")
            schema = [
                bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                bigquery.SchemaField("forecast_date", "DATE", mode="REQUIRED"),
                bigquery.SchemaField("generated_at", "TIMESTAMP", mode="REQUIRED"),
                bigquery.SchemaField("predicted_close", "FLOAT64"),
                bigquery.SchemaField("lower_bound_80", "FLOAT64"),
                bigquery.SchemaField("upper_bound_80", "FLOAT64"),
                bigquery.SchemaField("lower_bound_95", "FLOAT64"),
                bigquery.SchemaField("upper_bound_95", "FLOAT64"),
            ]
            job_config = bigquery.LoadJobConfig(
                schema=schema,
                write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
            )
            job = client.load_table_from_dataframe(
                forecast_df,
                table_id,
                job_config=job_config,
                location=self.location,
            )
            job.result()
            return len(forecast_df)

        with self._tracer.start_as_current_span("bigquery.store_forecast") as span:
            span.set_attribute("stock.symbol", symbol)
            span.set_attribute("forecast.rows", len(forecast_df))
            try:
                count = await asyncio.to_thread(_append_forecasts)
                logger.info("Stored %d forecast rows for %s", count, symbol)
                return count
            except GoogleAPIError as exc:
                logger.error("Failed storing forecast for %s: %s", symbol, exc)
                raise

    async def get_latest_prices(self, symbol: str, days: int = 365) -> list[dict[str, Any]]:
        """Query trailing ``days`` of OHLCV price history for ``symbol`` sorted ascending by date."""
        if days <= 0:
            raise ValueError(f"days must be positive, got {days!r}")

        table_id = self._table_ref("stock_prices")
        sql = f"""
        SELECT symbol, date, open, high, low, close, adj_close, volume
        FROM `{table_id}`
        WHERE symbol = @symbol
          AND date >= DATE_SUB(CURRENT_DATE(), INTERVAL @days DAY)
        ORDER BY date ASC
        """
        params = [
            bigquery.ScalarQueryParameter("symbol", "STRING", symbol),
            bigquery.ScalarQueryParameter("days", "INT64", int(days)),
        ]
        rows = await self.execute_query(sql, params=params, operation="get_latest_prices")

        formatted: list[dict[str, Any]] = []
        for row in rows:
            formatted.append(
                {
                    "symbol": row.get("symbol", symbol),
                    "date": _to_iso_date(row["date"]) if row.get("date") is not None else None,
                    "open": _safe_float(row.get("open")),
                    "high": _safe_float(row.get("high")),
                    "low": _safe_float(row.get("low")),
                    "close": _safe_float(row.get("close")),
                    "adj_close": _safe_float(row.get("adj_close")),
                    "volume": int(row["volume"]) if row.get("volume") is not None else None,
                }
            )
        return formatted

    async def get_model_age_days(self, model_name: str) -> Optional[float]:
        """Return age in days of a BigQuery ML model, or ``None`` if it does not exist."""

        def _fetch_age() -> Optional[float]:
            model_id = self._model_ref(model_name)
            try:
                model = self.get_client().get_model(model_id)
            except NotFound:
                return None
            ref_time = getattr(model, "modified", None) or getattr(model, "created", None)
            if ref_time is None:
                return 0.0
            if ref_time.tzinfo is None:
                ref_time = ref_time.replace(tzinfo=timezone.utc)
            delta = datetime.now(timezone.utc) - ref_time
            return max(0.0, delta.total_seconds() / 86400.0)

        return await asyncio.to_thread(_fetch_age)

    async def store_sentiment(self, symbol: str, entries: list[dict[str, Any]]) -> int:
        """Persist article sentiment scores into ``sentiment_scores`` table."""
        if not entries:
            return 0

        rows = []
        today = datetime.now(timezone.utc).date()
        for entry in entries:
            raw_date = entry.get("date") or entry.get("published_at")
            parsed_date = (
                pd.to_datetime(_to_iso_date(raw_date)).date() if raw_date else today
            )
            rows.append(
                {
                    "symbol": symbol,
                    "date": parsed_date,
                    "score": _safe_float(entry.get("score")),
                    "source": str(entry.get("source") or "Google News")[:256],
                    "headline": str(entry.get("headline") or entry.get("title") or "")[:1024],
                }
            )

        df = pd.DataFrame(rows)

        def _append_sentiment() -> int:
            client = self.get_client()
            table_id = self._table_ref("sentiment_scores")
            schema = [
                bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                bigquery.SchemaField("date", "DATE", mode="REQUIRED"),
                bigquery.SchemaField("score", "FLOAT64"),
                bigquery.SchemaField("source", "STRING"),
                bigquery.SchemaField("headline", "STRING"),
            ]
            job = client.load_table_from_dataframe(
                df,
                table_id,
                job_config=bigquery.LoadJobConfig(
                    schema=schema,
                    write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
                ),
                location=self.location,
            )
            job.result()
            return len(df)

        return await asyncio.to_thread(_append_sentiment)

    async def store_fundamentals(self, symbol: str, fundamentals: dict[str, Any]) -> int:
        """Upsert fundamental metrics for ``symbol`` on the given date into ``stock_fundamentals``."""
        if not fundamentals:
            return 0

        row_date = (
            pd.to_datetime(_to_iso_date(fundamentals["date"])).date()
            if fundamentals.get("date")
            else datetime.now(timezone.utc).date()
        )
        df = pd.DataFrame(
            [
                {
                    "symbol": symbol,
                    "date": row_date,
                    "pe_ratio": _safe_float(fundamentals.get("pe_ratio")),
                    "eps": _safe_float(fundamentals.get("eps")),
                    "market_cap": _safe_float(fundamentals.get("market_cap")),
                    "dividend_yield": _safe_float(fundamentals.get("dividend_yield")),
                    "fifty_two_week_high": _safe_float(fundamentals.get("fifty_two_week_high")),
                    "fifty_two_week_low": _safe_float(fundamentals.get("fifty_two_week_low")),
                }
            ]
        )

        def _upsert() -> int:
            client = self.get_client()
            target_table = self._table_ref("stock_fundamentals")
            staging_table = self._table_ref(f"_staging_fund_{uuid.uuid4().hex[:12]}")
            schema = [
                bigquery.SchemaField("symbol", "STRING", mode="REQUIRED"),
                bigquery.SchemaField("date", "DATE", mode="REQUIRED"),
                bigquery.SchemaField("pe_ratio", "FLOAT64"),
                bigquery.SchemaField("eps", "FLOAT64"),
                bigquery.SchemaField("market_cap", "FLOAT64"),
                bigquery.SchemaField("dividend_yield", "FLOAT64"),
                bigquery.SchemaField("fifty_two_week_high", "FLOAT64"),
                bigquery.SchemaField("fifty_two_week_low", "FLOAT64"),
            ]
            try:
                job = client.load_table_from_dataframe(
                    df,
                    staging_table,
                    job_config=bigquery.LoadJobConfig(
                        schema=schema,
                        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                    ),
                    location=self.location,
                )
                job.result()
                merge_sql = f"""
                MERGE `{target_table}` T
                USING `{staging_table}` S
                ON T.symbol = S.symbol AND T.date = S.date
                WHEN MATCHED THEN
                  UPDATE SET
                    pe_ratio = S.pe_ratio,
                    eps = S.eps,
                    market_cap = S.market_cap,
                    dividend_yield = S.dividend_yield,
                    fifty_two_week_high = S.fifty_two_week_high,
                    fifty_two_week_low = S.fifty_two_week_low
                WHEN NOT MATCHED THEN
                  INSERT (symbol, date, pe_ratio, eps, market_cap, dividend_yield, fifty_two_week_high, fifty_two_week_low)
                  VALUES (S.symbol, S.date, S.pe_ratio, S.eps, S.market_cap, S.dividend_yield, S.fifty_two_week_high, S.fifty_two_week_low)
                """
                client.query(merge_sql, location=self.location).result()
                return 1
            finally:
                client.delete_table(staging_table, not_found_ok=True)

        return await asyncio.to_thread(_upsert)
