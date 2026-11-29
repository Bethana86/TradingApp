"""Forecast service orchestrating 12-week BigQuery ML TimesFM AI.FORECAST predictions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .bigquery_service import BigQueryService
from .cache_service import cache_service
from .data_ingestion import DataIngestionService
from .observability import get_logger

try:
    from ..config import get_settings
    from ..models.schemas import ForecastPoint, ForecastResult
except (ImportError, ValueError):
    from config import get_settings  # type: ignore[no-redef]
    from models.schemas import ForecastPoint, ForecastResult  # type: ignore[no-redef]

logger = get_logger(__name__)


class ForecastService:
    """Generates 12-week probabilistic price forecasts via BigQuery ML TimesFM."""

    def __init__(self, bigquery_service: BigQueryService | None = None) -> None:
        self.settings = get_settings()
        self.bq = bigquery_service or BigQueryService()
        self.ingestion = DataIngestionService(bigquery_service=self.bq)

    async def generate_forecast(self, symbol: str, horizon_days: int = 84) -> ForecastResult:
        """Run or retrieve a BigQuery ML TimesFM AI.FORECAST for ``symbol``."""
        normalized = self.settings.normalize_nifty50_symbol(symbol)
        cache_key = f"forecast:{normalized}:{horizon_days}"
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

        existing_prices = await self.bq.get_latest_prices(normalized, days=365)
        if len(existing_prices) < 30:
            logger.info("Bootstrapping historical prices in BigQuery for %s", normalized)
            df = await self.ingestion.fetch_stock_data(normalized, period="2y")
            if df is not None and not df.empty:
                await self.bq.store_prices(normalized, df)

        raw_points: list[dict[str, Any]] = await self.bq.run_forecast(normalized, horizon=horizon_days)

        points: list[ForecastPoint] = []
        for item in raw_points:
            pred = item.get("predicted_close")
            if pred is None:
                continue
            pred_val = max(0.0, float(pred))
            l80 = item.get("lower_bound_80")
            u80 = item.get("upper_bound_80")
            l95 = item.get("lower_bound_95")
            u95 = item.get("upper_bound_95")
            points.append(
                ForecastPoint(
                    date=item["forecast_date"],
                    predicted_close=round(pred_val, 2),
                    lower_bound_80=round(max(0.0, float(l80 if l80 is not None else pred_val * 0.95)), 2),
                    upper_bound_80=round(max(0.0, float(u80 if u80 is not None else pred_val * 1.05)), 2),
                    lower_bound_95=round(max(0.0, float(l95 if l95 is not None else pred_val * 0.90)), 2),
                    upper_bound_95=round(max(0.0, float(u95 if u95 is not None else pred_val * 1.10)), 2),
                )
            )

        result = ForecastResult(
            symbol=normalized,
            name=self.settings.NIFTY50_SYMBOLS.get(normalized, normalized.replace(".NS", "")),
            generated_at=datetime.now(timezone.utc),
            horizon_days=horizon_days,
            forecast_points=points,
            model_info={
                "model_type": "BigQuery ML TimesFM (AI.FORECAST)",
                "confidence_levels": [0.80, 0.95],
                "holiday_region": "IN",
            },
        )
        cache_service.set(cache_key, result, ttl=self.settings.CACHE_TTL_SECONDS)
        return result
