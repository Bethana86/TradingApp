"""Recommendation service synthesizing technicals, TimesFM forecasts, and sentiment."""

from __future__ import annotations

import asyncio
from typing import Any

from .cache_service import cache_service
from .observability import get_logger

try:
    from ..agents.recommendation_agent import generate_recommendation
    from ..config import get_settings
    from ..models.schemas import DEFAULT_DISCLAIMER, Recommendation
except (ImportError, ValueError):
    from agents.recommendation_agent import generate_recommendation  # type: ignore[no-redef]
    from config import get_settings  # type: ignore[no-redef]
    from models.schemas import DEFAULT_DISCLAIMER, Recommendation  # type: ignore[no-redef]

logger = get_logger(__name__)


class RecommendationService:
    """Produces structured BUY/SELL/HOLD recommendations for Nifty 50 stocks."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def get_recommendation(self, symbol: str) -> Recommendation:
        """Generate or retrieve a cached AI recommendation for ``symbol``."""
        normalized = self.settings.normalize_nifty50_symbol(symbol)
        cache_key = f"recommendation:{normalized}"
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

        raw: dict[str, Any] = await asyncio.to_thread(generate_recommendation, normalized)
        if raw.get("status") == "error":
            raise ValueError(raw.get("error") or f"Unable to generate recommendation for {normalized}")

        current_price = float(raw.get("current_price") or 100.0)
        target_price = float(raw.get("target_price") or current_price * 1.05)
        stop_loss = float(raw.get("stop_loss") or current_price * 0.95)

        rec = Recommendation(
            symbol=normalized,
            name=self.settings.NIFTY50_SYMBOLS.get(normalized, normalized.replace(".NS", "")),
            action=str(raw.get("action") or "HOLD").upper(),
            confidence=float(raw.get("confidence") or 50.0),
            target_price=round(max(0.01, target_price), 2),
            stop_loss=round(max(0.01, stop_loss), 2),
            risk_level=str(raw.get("risk_level") or "medium"),
            reasoning=str(raw.get("reasoning") or "Synthesized from technicals, forecast, and sentiment."),
            disclaimer=str(raw.get("disclaimer") or DEFAULT_DISCLAIMER),
        )
        cache_service.set(cache_key, rec, ttl=self.settings.CACHE_TTL_SECONDS)
        return rec

    async def get_all_recommendations(self, limit: int = 15) -> list[Recommendation]:
        """Generate recommendations for top Nifty 50 stocks concurrently."""
        symbols = list(self.settings.NIFTY50_SYMBOLS.keys())[:limit]
        tasks = [self.get_recommendation(sym) for sym in symbols]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        recommendations: list[Recommendation] = []
        for item in results:
            if isinstance(item, Recommendation):
                recommendations.append(item)
        return recommendations
