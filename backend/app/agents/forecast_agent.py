"""Quantitative Stock Forecasting Agent using TimesFM via BigQuery ML.

Provides Google ADK agent and asynchronous FunctionTools that connect to
Google Cloud BigQuery, ensure/manage time-series forecasting resources, run
TimesFM (`AI.FORECAST`) and BigQuery ML (`CREATE OR REPLACE MODEL` / `ML.FORECAST`)
with both 80% and 95% confidence bands, and summarize multi-week forecasts.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any

from google.adk.agents import Agent
from google.adk.tools import FunctionTool
from google.api_core.exceptions import GoogleAPIError, NotFound
from google.auth.exceptions import DefaultCredentialsError
from google.cloud import bigquery

try:
    from .analysis_agent import normalize_nse_symbol
except ImportError:
    try:
        from analysis_agent import normalize_nse_symbol  # type: ignore[no-redef]
    except ImportError:

        def normalize_nse_symbol(symbol: str) -> tuple[str, str]:  # type: ignore[misc]
            cleaned = symbol.strip().upper()
            if not cleaned:
                raise ValueError("Stock symbol must be a non-empty string.")
            if cleaned.startswith("^"):
                return cleaned, cleaned
            if cleaned.endswith((".NS", ".BO")):
                return cleaned.rsplit(".", 1)[0], cleaned
            return cleaned, f"{cleaned}.NS"


logger = logging.getLogger(__name__)

MODEL_NAME = "gemini-2.5-flash"

DEFAULT_DATASET = "niftyai_data"
DEFAULT_TABLE = "stock_prices"
DEFAULT_TIMESFM_MODEL = "TimesFM 2.0"


def _validate_sql_identifier(identifier: str, label: str) -> str:
    """Validate BigQuery project/dataset/table/model identifier components."""
    cleaned = identifier.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", cleaned):
        raise ValueError(f"Invalid BigQuery {label} identifier: {identifier!r}")
    return cleaned


def _sanitize_model_suffix(symbol: str) -> str:
    """Convert an NSE symbol (e.g. 'BAJAJ-AUTO' or 'M&M') into a safe BQ identifier."""
    sanitized = re.sub(r"[^A-Za-z0-9_]", "_", symbol.upper()).strip("_")
    return sanitized or "STOCK"


def _get_bigquery_config() -> dict[str, str | None]:
    """Read BigQuery configuration from environment variables."""
    project_id = (
        os.getenv("GCP_PROJECT_ID")
        or os.getenv("BIGQUERY_PROJECT")
        or os.getenv("GOOGLE_CLOUD_PROJECT")
        or os.getenv("GCP_PROJECT")
    )
    dataset = os.getenv("BQ_DATASET") or os.getenv("BIGQUERY_DATASET") or DEFAULT_DATASET
    table = os.getenv("BIGQUERY_STOCK_TABLE", DEFAULT_TABLE)
    timesfm_model = os.getenv("BIGQUERY_TIMESFM_MODEL", DEFAULT_TIMESFM_MODEL)
    location = os.getenv("BQ_LOCATION") or os.getenv("BIGQUERY_LOCATION") or "asia-south1"
    return {
        "project_id": project_id,
        "dataset": _validate_sql_identifier(dataset, "dataset"),
        "table": _validate_sql_identifier(table, "table"),
        "timesfm_model": timesfm_model,
        "location": location,
    }


def _create_bigquery_client(
    project_id: str | None = None, location: str | None = None
) -> bigquery.Client:
    """Create a BigQuery client using explicit project or ADC defaults."""
    kwargs: dict[str, Any] = {}
    if project_id:
        kwargs["project"] = project_id
    if location:
        kwargs["location"] = location
    return bigquery.Client(**kwargs)


def _format_timestamp(ts: Any) -> str:
    """Format BigQuery timestamp/date values consistently as ISO date strings."""
    if ts is None:
        return ""
    if hasattr(ts, "strftime"):
        return ts.strftime("%Y-%m-%d")
    return str(ts)[:10]


def _query_ai_forecast(
    client: bigquery.Client,
    source_table_fqn: str,
    clean_symbol: str,
    horizon_days: int,
    confidence_level: float,
    timesfm_model: str,
) -> list[dict[str, Any]]:
    """Run BigQuery ML AI.FORECAST with TimesFM for a given confidence level."""
    sql = f"""
    SELECT
        forecast_timestamp,
        forecast_value,
        prediction_interval_lower_bound,
        prediction_interval_upper_bound,
        confidence_level
    FROM AI.FORECAST(
        (
            SELECT
                TIMESTAMP(date) AS ts,
                CAST(close AS FLOAT64) AS close
            FROM `{source_table_fqn}`
            WHERE UPPER(symbol) IN (@symbol, @yf_symbol)
              AND close IS NOT NULL
            ORDER BY date ASC
        ),
        timestamp_col => 'ts',
        data_col => 'close',
        model => @timesfm_model,
        horizon => @horizon,
        confidence_level => @confidence_level
    )
    ORDER BY forecast_timestamp ASC
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("symbol", "STRING", clean_symbol),
            bigquery.ScalarQueryParameter("yf_symbol", "STRING", f"{clean_symbol}.NS"),
            bigquery.ScalarQueryParameter("timesfm_model", "STRING", timesfm_model),
            bigquery.ScalarQueryParameter("horizon", "INT64", horizon_days),
            bigquery.ScalarQueryParameter("confidence_level", "FLOAT64", confidence_level),
        ]
    )
    rows = client.query(sql, job_config=job_config).result()
    return [dict(row.items()) for row in rows]


def _ensure_time_series_model(
    client: bigquery.Client,
    project_id: str,
    dataset: str,
    table: str,
    clean_symbol: str,
) -> str:
    """Check if the BigQuery ML TIME_SERIES model exists; create it if missing."""
    safe_symbol = _sanitize_model_suffix(clean_symbol)
    model_name = f"timesfm_ts_{safe_symbol.lower()}"
    model_fqn = f"{project_id}.{dataset}.{model_name}"
    source_table_fqn = f"{project_id}.{dataset}.{table}"

    try:
        client.get_model(model_fqn)
        logger.debug("BigQuery ML model %s already exists.", model_fqn)
        return model_fqn
    except NotFound:
        logger.info("Creating BigQuery ML TIME_SERIES model %s.", model_fqn)

    # BigQuery DDL CREATE OR REPLACE MODEL does not support query parameters for
    # filtering literals inside SELECT in all configurations, so clean_symbol is
    # strictly validated before interpolation.
    safe_literal_symbol = re.sub(r"[^A-Za-z0-9._^-]", "", clean_symbol)
    create_sql = f"""
    CREATE OR REPLACE MODEL `{model_fqn}`
    OPTIONS(
        model_type = 'ARIMA_PLUS',
        time_series_timestamp_col = 'ts',
        time_series_data_col = 'close',
        data_frequency = 'DAILY',
        auto_arima = TRUE,
        holiday_region = 'IN'
    ) AS
    SELECT
        TIMESTAMP(date) AS ts,
        CAST(close AS FLOAT64) AS close
    FROM `{source_table_fqn}`
    WHERE UPPER(symbol) = '{safe_literal_symbol}'
      AND close IS NOT NULL
    ORDER BY date ASC
    """
    client.query(create_sql).result()
    return model_fqn


def _query_ml_forecast(
    client: bigquery.Client,
    model_fqn: str,
    horizon_days: int,
    confidence_level: float,
) -> list[dict[str, Any]]:
    """Execute BigQuery ML.FORECAST against a TIME_SERIES model."""
    sql = f"""
    SELECT
        forecast_timestamp,
        forecast_value,
        prediction_interval_lower_bound,
        prediction_interval_upper_bound,
        confidence_level
    FROM ML.FORECAST(
        MODEL `{model_fqn}`,
        STRUCT(
            @horizon AS horizon,
            @confidence_level AS confidence_level
        )
    )
    ORDER BY forecast_timestamp ASC
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("horizon", "INT64", horizon_days),
            bigquery.ScalarQueryParameter("confidence_level", "FLOAT64", confidence_level),
        ]
    )
    rows = client.query(sql, job_config=job_config).result()
    return [dict(row.items()) for row in rows]


def _get_latest_bq_price(
    client: bigquery.Client, source_table_fqn: str, clean_symbol: str
) -> float | None:
    """Fetch the most recent closing price from BigQuery for return calculations."""
    sql = f"""
    SELECT CAST(close AS FLOAT64) AS close
    FROM `{source_table_fqn}`
    WHERE UPPER(symbol) = @symbol
      AND close IS NOT NULL
    ORDER BY date DESC
    LIMIT 1
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("symbol", "STRING", clean_symbol),
        ]
    )
    rows = list(client.query(sql, job_config=job_config).result())
    if not rows:
        return None
    val = rows[0].get("close")
    return round(float(val), 2) if val is not None else None


def _merge_confidence_bands(
    rows_80: list[dict[str, Any]], rows_95: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Combine 80% and 95% BigQuery forecast rows keyed by timestamp."""
    by_ts: dict[str, dict[str, Any]] = {}

    for row in rows_80:
        ts_str = _format_timestamp(row.get("forecast_timestamp"))
        if not ts_str:
            continue
        by_ts[ts_str] = {
            "date": ts_str,
            "forecast_price": round(float(row["forecast_value"]), 2),
            "ci_80_lower": round(float(row["prediction_interval_lower_bound"]), 2),
            "ci_80_upper": round(float(row["prediction_interval_upper_bound"]), 2),
            "ci_95_lower": None,
            "ci_95_upper": None,
        }

    for row in rows_95:
        ts_str = _format_timestamp(row.get("forecast_timestamp"))
        if not ts_str:
            continue
        entry = by_ts.setdefault(
            ts_str,
            {
                "date": ts_str,
                "forecast_price": round(float(row["forecast_value"]), 2),
                "ci_80_lower": None,
                "ci_80_upper": None,
                "ci_95_lower": None,
                "ci_95_upper": None,
            },
        )
        entry["ci_95_lower"] = round(float(row["prediction_interval_lower_bound"]), 2)
        entry["ci_95_upper"] = round(float(row["prediction_interval_upper_bound"]), 2)

    return [by_ts[k] for k in sorted(by_ts.keys())]


def _run_timesfm_forecast_sync(symbol: str, horizon_days: int = 84) -> dict[str, Any]:
    """Synchronous BigQuery ML forecast pipeline (TimesFM AI.FORECAST + BQML fallback)."""
    if horizon_days < 1 or horizon_days > 365:
        return {
            "status": "error",
            "symbol": symbol,
            "error": "horizon_days must be between 1 and 365.",
        }

    clean_symbol, yf_symbol = normalize_nse_symbol(symbol)
    cfg = _get_bigquery_config()

    try:
        client = _create_bigquery_client(
            project_id=cfg["project_id"],
            location=cfg["location"],
        )
    except DefaultCredentialsError as exc:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": (
                "Google Cloud credentials not found for BigQuery ML forecasting. "
                "Set GOOGLE_APPLICATION_CREDENTIALS or run `gcloud auth application-default login`."
            ),
            "details": str(exc),
        }
    except Exception as exc:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": f"Unable to connect to BigQuery: {exc}",
        }

    project_id = client.project
    if not project_id:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": "No Google Cloud project configured. Set GOOGLE_CLOUD_PROJECT or BIGQUERY_PROJECT.",
        }

    project_id = _validate_sql_identifier(project_id, "project")
    dataset = cfg["dataset"] or DEFAULT_DATASET
    table = cfg["table"] or DEFAULT_TABLE
    timesfm_model = cfg["timesfm_model"] or DEFAULT_TIMESFM_MODEL
    source_table_fqn = f"{project_id}.{dataset}.{table}"

    model_used = f"BigQuery ML AI.FORECAST ({timesfm_model})"
    rows_80: list[dict[str, Any]]
    rows_95: list[dict[str, Any]]

    try:
        # Step 1/2: Check/ensure BQML TIME_SERIES model when configured or as fallback,
        # and run AI.FORECAST with TimesFM first for zero-shot foundation-model forecasts.
        try:
            rows_80 = _query_ai_forecast(
                client=client,
                source_table_fqn=source_table_fqn,
                clean_symbol=clean_symbol,
                horizon_days=horizon_days,
                confidence_level=0.80,
                timesfm_model=timesfm_model,
            )
            rows_95 = _query_ai_forecast(
                client=client,
                source_table_fqn=source_table_fqn,
                clean_symbol=clean_symbol,
                horizon_days=horizon_days,
                confidence_level=0.95,
                timesfm_model=timesfm_model,
            )
        except GoogleAPIError as ai_exc:
            logger.info(
                "AI.FORECAST unavailable (%s); ensuring TIME_SERIES model and running ML.FORECAST.",
                ai_exc,
            )
            model_fqn = _ensure_time_series_model(
                client=client,
                project_id=project_id,
                dataset=dataset,
                table=table,
                clean_symbol=clean_symbol,
            )
            model_used = f"BigQuery ML ML.FORECAST ({model_fqn})"
            rows_80 = _query_ml_forecast(
                client=client,
                model_fqn=model_fqn,
                horizon_days=horizon_days,
                confidence_level=0.80,
            )
            rows_95 = _query_ml_forecast(
                client=client,
                model_fqn=model_fqn,
                horizon_days=horizon_days,
                confidence_level=0.95,
            )
    except (GoogleAPIError, ValueError) as exc:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "source_table": source_table_fqn,
            "error": f"BigQuery ML forecast failed for {clean_symbol}: {exc}",
        }

    forecast_points = _merge_confidence_bands(rows_80, rows_95)
    if not forecast_points:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "source_table": source_table_fqn,
            "error": (
                f"Forecast query returned no points for '{clean_symbol}'. "
                f"Verify historical prices exist in `{source_table_fqn}`."
            ),
        }

    latest_price = _get_latest_bq_price(client, source_table_fqn, clean_symbol)
    start_forecast = forecast_points[0]["forecast_price"]
    end_forecast = forecast_points[-1]["forecast_price"]
    baseline_price = latest_price if latest_price else start_forecast

    expected_change = (
        round(end_forecast - baseline_price, 2) if baseline_price else None
    )
    expected_return_pct = (
        round(((end_forecast - baseline_price) / baseline_price) * 100.0, 2)
        if baseline_price and baseline_price > 0
        else None
    )

    if expected_return_pct is None:
        trend_direction = "neutral"
    elif expected_return_pct >= 5.0:
        trend_direction = "bullish"
    elif expected_return_pct <= -5.0:
        trend_direction = "bearish"
    else:
        trend_direction = "sideways"

    return {
        "status": "success",
        "symbol": clean_symbol,
        "yf_symbol": yf_symbol,
        "model": model_used,
        "horizon_days": horizon_days,
        "horizon_weeks": round(horizon_days / 7.0, 1),
        "currency": "INR",
        "last_observed_price": latest_price,
        "forecast_start_date": forecast_points[0]["date"],
        "forecast_end_date": forecast_points[-1]["date"],
        "forecast_start_price": start_forecast,
        "forecast_end_price": end_forecast,
        "expected_change": expected_change,
        "expected_return_percent": expected_return_pct,
        "trend_direction": trend_direction,
        "end_ci_80": {
            "lower": forecast_points[-1]["ci_80_lower"],
            "upper": forecast_points[-1]["ci_80_upper"],
        },
        "end_ci_95": {
            "lower": forecast_points[-1]["ci_95_lower"],
            "upper": forecast_points[-1]["ci_95_upper"],
        },
        "forecast_points": forecast_points,
    }


async def run_timesfm_forecast(symbol: str, horizon_days: int = 84) -> dict[str, Any]:
    """Run BigQuery ML time-series forecasting (TimesFM AI.FORECAST) for an NSE stock.

    Connects to BigQuery via ForecastService, bootstraps historical prices if needed,
    runs AI.FORECAST with TimesFM at 80% and 95% prediction intervals over the
    requested horizon (default 84 days / 12 weeks).

    Args:
        symbol: NSE stock symbol (e.g., 'RELIANCE', 'TCS', 'INFY').
        horizon_days: Forecast horizon in days (default: 84 for 12-week outlook).

    Returns:
        Dictionary containing forecast trajectory points with 80% and 95%
        confidence bands, projected return percentage, and trend direction.
    """
    if horizon_days < 1 or horizon_days > 365:
        return {
            "status": "error",
            "symbol": symbol,
            "error": "horizon_days must be between 1 and 365.",
        }

    try:
        clean_symbol, yf_symbol = normalize_nse_symbol(symbol)
        try:
            from ..services.forecast_service import ForecastService
        except ImportError:
            from services.forecast_service import ForecastService  # type: ignore[no-redef]

        svc = ForecastService()
        result = await svc.generate_forecast(yf_symbol, horizon_days=horizon_days)
        pts = result.forecast_points
        if not pts:
            return {
                "status": "error",
                "symbol": clean_symbol,
                "yf_symbol": yf_symbol,
                "error": f"Forecast query returned no points for {yf_symbol}.",
            }

        formatted_points = [
            {
                "date": pt.date.isoformat(),
                "forecast_price": pt.predicted_close,
                "ci_80_lower": pt.lower_bound_80,
                "ci_80_upper": pt.upper_bound_80,
                "ci_95_lower": pt.lower_bound_95,
                "ci_95_upper": pt.upper_bound_95,
            }
            for pt in pts
        ]

        latest_rows = await svc.bq.get_latest_prices(yf_symbol, days=30)
        latest_price = (
            round(float(latest_rows[-1]["close"]), 2)
            if latest_rows and latest_rows[-1].get("close") is not None
            else None
        )
        start_forecast = formatted_points[0]["forecast_price"]
        end_forecast = formatted_points[-1]["forecast_price"]
        baseline_price = latest_price if latest_price else start_forecast

        expected_change = round(end_forecast - baseline_price, 2) if baseline_price else None
        expected_return_pct = (
            round(((end_forecast - baseline_price) / baseline_price) * 100.0, 2)
            if baseline_price and baseline_price > 0
            else None
        )

        if expected_return_pct is None:
            trend_direction = "neutral"
        elif expected_return_pct >= 5.0:
            trend_direction = "bullish"
        elif expected_return_pct <= -5.0:
            trend_direction = "bearish"
        else:
            trend_direction = "sideways"

        return {
            "status": "success",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "model": "BigQuery ML TimesFM (AI.FORECAST)",
            "horizon_days": horizon_days,
            "horizon_weeks": round(horizon_days / 7.0, 1),
            "currency": "INR",
            "last_observed_price": latest_price,
            "forecast_start_date": formatted_points[0]["date"],
            "forecast_end_date": formatted_points[-1]["date"],
            "forecast_start_price": start_forecast,
            "forecast_end_price": end_forecast,
            "expected_change": expected_change,
            "expected_return_percent": expected_return_pct,
            "trend_direction": trend_direction,
            "end_ci_80": {
                "lower": formatted_points[-1]["ci_80_lower"],
                "upper": formatted_points[-1]["ci_80_upper"],
            },
            "end_ci_95": {
                "lower": formatted_points[-1]["ci_95_lower"],
                "upper": formatted_points[-1]["ci_95_upper"],
            },
            "forecast_points": formatted_points,
        }
    except Exception as exc:
        logger.exception("Unexpected error in run_timesfm_forecast for %s", symbol)
        return {
            "status": "error",
            "symbol": symbol,
            "error": str(exc),
        }


async def get_forecast_summary(symbol: str, horizon_days: int = 84) -> str:
    """Return a concise natural-language summary of the 12-week BigQuery ML forecast.

    Args:
        symbol: NSE stock symbol (e.g., 'RELIANCE', 'HDFCBANK').
        horizon_days: Forecast horizon in days (default: 84).

    Returns:
        Formatted human-readable summary with projected targets and confidence bands.
    """
    result = await run_timesfm_forecast(symbol=symbol, horizon_days=horizon_days)
    if result.get("status") != "success":
        return (
            f"Unable to generate BigQuery ML TimesFM forecast for {symbol}: "
            f"{result.get('error', 'Unknown error')}. "
            "Ensure GOOGLE_CLOUD_PROJECT, BigQuery credentials, and the historical "
            "price table are configured."
        )

    ci80 = result.get("end_ci_80") or {}
    ci95 = result.get("end_ci_95") or {}
    baseline = result.get("last_observed_price") or result.get("forecast_start_price")
    expected_ret = result.get("expected_return_percent")
    expected_ret_str = f"{expected_ret:+.2f}%" if expected_ret is not None else "N/A"

    return (
        f"Quantitative Forecast Summary for {result['symbol']} ({result['model']}):\n"
        f"- Horizon: {result['horizon_days']} days ({result['horizon_weeks']} weeks), "
        f"{result['forecast_start_date']} to {result['forecast_end_date']}\n"
        f"- Baseline Price: ₹{baseline}\n"
        f"- Projected End Price: ₹{result['forecast_end_price']} "
        f"({expected_ret_str} expected move, "
        f"trend: {result['trend_direction']})\n"
        f"- 80% Confidence Band at Horizon: ₹{ci80.get('lower')} to ₹{ci80.get('upper')}\n"
        f"- 95% Confidence Band at Horizon: ₹{ci95.get('lower')} to ₹{ci95.get('upper')}\n"
        "Note: Statistical forecasts reflect historical price dynamics and carry uncertainty."
    )


run_timesfm_forecast_tool = FunctionTool(run_timesfm_forecast)
get_forecast_summary_tool = FunctionTool(get_forecast_summary)

FORECAST_AGENT_INSTRUCTION = """You are a Quantitative Forecasting Expert specializing in Indian equities (NSE / Nifty 50) using Google TimesFM via BigQuery ML.

Your role:
- Run multi-horizon quantitative price forecasts using `run_timesfm_forecast` (default 84 days / 12 weeks)
- Provide clear natural-language forecast interpretations via `get_forecast_summary`

Guidelines:
- Always report both the 80% confidence interval (tighter likely range) and the 95% confidence interval (wider tail-risk range) in INR (₹).
- Explain uncertainty width clearly: wider prediction bands indicate higher historical volatility.
- If BigQuery ML returns a configuration or data-availability error, report the exact issue transparently without fabricating forecast numbers.
- Remind users that quantitative forecasts are statistical estimates, not guarantees or financial advice.
"""


def create_forecast_agent(model: str = MODEL_NAME) -> Agent:
    """Create a fresh stock_forecast_agent instance."""
    return Agent(
        name="stock_forecast_agent",
        model=model,
        description=(
            "Quantitative price forecasting specialist using BigQuery ML TimesFM to "
            "produce 12-week price trajectories with 80% and 95% confidence intervals."
        ),
        instruction=FORECAST_AGENT_INSTRUCTION,
        tools=[
            run_timesfm_forecast_tool,
            get_forecast_summary_tool,
        ],
    )


forecast_agent: Agent = create_forecast_agent()

__all__ = [
    "create_forecast_agent",
    "forecast_agent",
    "get_forecast_summary",
    "get_forecast_summary_tool",
    "run_timesfm_forecast",
    "run_timesfm_forecast_tool",
]
