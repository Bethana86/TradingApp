"""Batch ingestion service adapter for daily Nifty 50 market data updates."""

from __future__ import annotations

import time
from typing import Any

from .cache_service import cache_service
from .data_ingestion import DataIngestionService
from .observability import get_logger

try:
    from ..models.schemas import BatchIngestionResult
except (ImportError, ValueError):
    from models.schemas import BatchIngestionResult  # type: ignore[no-redef]

logger = get_logger(__name__)


class IngestionService:
    """Triggers daily batch ingestion of Nifty 50 prices and BigQuery ML model updates."""

    def __init__(self, ingestion: DataIngestionService | None = None) -> None:
        self.ingestion = ingestion or DataIngestionService()

    async def ingest_all(self) -> BatchIngestionResult:
        """Run the daily batch ingestion pipeline and return a structured summary."""
        start = time.perf_counter()
        raw: dict[str, Any] = await self.ingestion.ingest_daily()
        duration = round(time.perf_counter() - start, 2)

        # Invalidate cached market data so fresh quotes and forecasts are served
        cache_service.clear()

        updated = int(raw.get("loaded_count", raw.get("stocks_updated", raw.get("succeeded", 0))) or 0)
        errors_raw = raw.get("errors", [])
        errors = [str(e) for e in errors_raw] if isinstance(errors_raw, list) else [str(errors_raw)]
        status = str(raw.get("status") or ("completed" if not errors else "completed_with_errors"))

        return BatchIngestionResult(
            status=status,
            stocks_updated=updated,
            errors=errors,
            duration_seconds=float(raw.get("duration_seconds", duration)),
        )
