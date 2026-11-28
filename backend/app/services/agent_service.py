"""Agent service wrapping the Google ADK StockMarketOrchestrator for WebSocket chat."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .observability import get_logger

try:
    from ..agents.orchestrator import StockMarketOrchestrator
    from ..models.schemas import AgentMessage
except (ImportError, ValueError):
    from agents.orchestrator import StockMarketOrchestrator  # type: ignore[no-redef]
    from models.schemas import AgentMessage  # type: ignore[no-redef]

logger = get_logger(__name__)


class AgentService:
    """Manages interactive conversations with the Google ADK multi-agent orchestrator."""

    def __init__(self) -> None:
        self.orchestrator = StockMarketOrchestrator()

    async def chat(self, user_text: str, session_id: str | None = None) -> AgentMessage:
        """Send a user prompt to the ADK orchestrator and return an ``AgentMessage``."""
        result: dict[str, Any] = await self.orchestrator.run_query(
            user_query=user_text,
            session_id=session_id,
        )
        if result.get("status") == "error":
            return AgentMessage(
                role="system",
                content=f"Agent error: {result.get('error', 'Unknown error')}",
                timestamp=datetime.now(timezone.utc),
            )
        content = result.get("response") or "I completed the analysis, but no text response was generated."
        return AgentMessage(
            role="assistant",
            content=str(content),
            timestamp=datetime.now(timezone.utc),
        )
