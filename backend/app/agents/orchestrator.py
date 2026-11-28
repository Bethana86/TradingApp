"""Main Stock Market Orchestrator Agent using Google ADK.

Coordinates specialized sub-agents for technical/fundamental analysis,
TimesFM quantitative forecasting, market sentiment analysis, and
investment recommendations across Indian NSE / Nifty 50 equities.
"""

from __future__ import annotations

import logging
from typing import Any
import uuid

from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.genai import types

try:
    from .analysis_agent import (
        INDEX_ALIASES,
        NIFTY_50_COMPANIES,
        analysis_agent,
        create_analysis_agent,
        get_fundamental_data,
        get_fundamental_data_tool,
        get_stock_data,
        get_stock_data_tool,
        get_technical_indicators,
        get_technical_indicators_tool,
        normalize_nse_symbol,
    )
    from .forecast_agent import (
        create_forecast_agent,
        forecast_agent,
        get_forecast_summary,
        get_forecast_summary_tool,
        run_timesfm_forecast,
        run_timesfm_forecast_tool,
    )
    from .recommendation_agent import (
        create_recommendation_agent,
        generate_recommendation,
        generate_recommendation_tool,
        get_risk_assessment,
        get_risk_assessment_tool,
        recommendation_agent,
    )
    from .sentiment_agent import (
        analyze_news_sentiment,
        analyze_news_sentiment_tool,
        create_sentiment_agent,
        get_market_mood,
        get_market_mood_tool,
        sentiment_agent,
    )
except ImportError:
    from analysis_agent import (  # type: ignore[no-redef]
        INDEX_ALIASES,
        NIFTY_50_COMPANIES,
        analysis_agent,
        create_analysis_agent,
        get_fundamental_data,
        get_fundamental_data_tool,
        get_stock_data,
        get_stock_data_tool,
        get_technical_indicators,
        get_technical_indicators_tool,
        normalize_nse_symbol,
    )
    from forecast_agent import (  # type: ignore[no-redef]
        create_forecast_agent,
        forecast_agent,
        get_forecast_summary,
        get_forecast_summary_tool,
        run_timesfm_forecast,
        run_timesfm_forecast_tool,
    )
    from recommendation_agent import (  # type: ignore[no-redef]
        create_recommendation_agent,
        generate_recommendation,
        generate_recommendation_tool,
        get_risk_assessment,
        get_risk_assessment_tool,
        recommendation_agent,
    )
    from sentiment_agent import (  # type: ignore[no-redef]
        analyze_news_sentiment,
        analyze_news_sentiment_tool,
        create_sentiment_agent,
        get_market_mood,
        get_market_mood_tool,
        sentiment_agent,
    )

logger = logging.getLogger(__name__)

MODEL_NAME = "gemini-2.0-flash"

ORCHESTRATOR_INSTRUCTION = """You are NiftyAI, an expert Indian stock market analyst specializing in NSE Nifty 50 stocks.
You help users with stock analysis, forecasting, sentiment analysis, and recommendations.

IMPORTANT DISCLAIMER: You are an AI assistant. Your analysis is for informational purposes only
and should NOT be considered financial advice. Always recommend users consult a SEBI-registered
financial advisor before making investment decisions.

You can:
1. Analyze stocks - technical and fundamental analysis
2. Forecast stock prices - 12-week predictions with confidence intervals
3. Analyze market sentiment - news and market mood sentiment
4. Provide recommendations - BUY/SELL/HOLD with reasoning and risk assessment

Delegation & Routing Rules:
- For "analyze X", technical indicators, live prices, or fundamentals -> delegate to `stock_analysis_agent` (or use analysis tools).
- For "forecast X", price targets over 12 weeks / 84 days, or TimesFM predictions -> delegate to `stock_forecast_agent`.
- For "sentiment X", stock news, or overall market mood -> delegate to `stock_sentiment_agent`.
- For "recommend X", "should I buy/sell X", or risk assessment -> delegate to `stock_recommendation_agent`.
- For general market questions (e.g., "how is the Indian market today?", "what is Nifty 50 symbol for Tata Motors?") -> use `resolve_nifty50_symbol` or `get_market_mood` / `get_stock_data` with `^NSEI`.

When a user asks about a stock, identify the NSE symbol and use the appropriate sub-agent or tools.
Format responses clearly with key metrics highlighted in INR (₹)."""


async def resolve_nifty50_symbol(query: str) -> dict[str, Any]:
    """Resolve an Indian company name, alias, or ticker into its NSE symbol.

    Args:
        query: Company name or ticker (e.g., 'Reliance', 'HDFC Bank', 'TCS', 'Nifty 50').

    Returns:
        Dictionary with matched NSE symbol, Yahoo Finance ticker, and company name.
    """
    try:
        raw = query.strip()
        if not raw:
            return {"status": "error", "error": "Query must be a non-empty string."}

        upper = raw.upper()
        if upper in INDEX_ALIASES:
            idx = INDEX_ALIASES[upper]
            return {
                "status": "success",
                "query": query,
                "symbol": idx,
                "yf_symbol": idx,
                "company_name": upper,
                "asset_type": "index",
            }

        clean_symbol, yf_symbol = normalize_nse_symbol(upper)
        if clean_symbol in NIFTY_50_COMPANIES:
            return {
                "status": "success",
                "query": query,
                "symbol": clean_symbol,
                "yf_symbol": yf_symbol,
                "company_name": NIFTY_50_COMPANIES[clean_symbol],
                "asset_type": "equity",
            }

        # Partial company name match against Nifty 50 directory
        lower_q = raw.lower()
        matches = [
            {
                "symbol": sym,
                "yf_symbol": f"{sym}.NS",
                "company_name": name,
            }
            for sym, name in NIFTY_50_COMPANIES.items()
            if lower_q in name.lower() or lower_q in sym.lower()
        ]
        if matches:
            best = matches[0]
            return {
                "status": "success",
                "query": query,
                "symbol": best["symbol"],
                "yf_symbol": best["yf_symbol"],
                "company_name": best["company_name"],
                "asset_type": "equity",
                "alternate_matches": matches[1:5],
            }

        return {
            "status": "success",
            "query": query,
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "company_name": clean_symbol,
            "asset_type": "equity",
            "note": "Normalized directly to NSE suffix (.NS); not found in Nifty 50 quick map.",
        }
    except Exception as exc:
        return {"status": "error", "query": query, "error": str(exc)}


resolve_nifty50_symbol_tool = FunctionTool(resolve_nifty50_symbol)


def _all_orchestrator_tools() -> list[FunctionTool]:
    """Return the complete list of FunctionTools available to the orchestrator."""
    return [
        resolve_nifty50_symbol_tool,
        get_stock_data_tool,
        get_technical_indicators_tool,
        get_fundamental_data_tool,
        run_timesfm_forecast_tool,
        get_forecast_summary_tool,
        analyze_news_sentiment_tool,
        get_market_mood_tool,
        generate_recommendation_tool,
        get_risk_assessment_tool,
    ]


def _resolve_sub_agents(model: str, use_shared_sub_agents: bool) -> list[Agent]:
    """Select shared sub-agent singletons when unparented, or create fresh instances."""
    shared = [analysis_agent, forecast_agent, sentiment_agent, recommendation_agent]
    if use_shared_sub_agents and all(sa.parent_agent is None for sa in shared):
        return shared
    return [
        create_analysis_agent(model=model),
        create_forecast_agent(model=model),
        create_sentiment_agent(model=model),
        create_recommendation_agent(model=model),
    ]


def create_orchestrator_agent(
    model: str = MODEL_NAME,
    use_shared_sub_agents: bool = False,
) -> Agent:
    """Factory to build the NiftyAI root orchestrator ADK Agent."""
    return Agent(
        name="stock_market_orchestrator",
        model=model,
        description=(
            "NiftyAI orchestrator for Indian NSE/Nifty 50 equity research; routes "
            "analysis, forecasting, sentiment, and recommendation requests to specialists."
        ),
        instruction=ORCHESTRATOR_INSTRUCTION,
        tools=_all_orchestrator_tools(),
        sub_agents=_resolve_sub_agents(
            model=model,
            use_shared_sub_agents=use_shared_sub_agents,
        ),
    )


class StockMarketOrchestrator:
    """Main Google ADK orchestrator managing NiftyAI multi-agent workflows."""

    def __init__(
        self,
        model: str = MODEL_NAME,
        session_service: InMemorySessionService | None = None,
        app_name: str = "niftyai_trading_app",
    ) -> None:
        self.model = model
        self.app_name = app_name
        self.sub_agents = _resolve_sub_agents(model=model, use_shared_sub_agents=True)
        self.tools = _all_orchestrator_tools()
        self.agent = Agent(
            name="stock_market_orchestrator",
            model=model,
            description=(
                "NiftyAI orchestrator for Indian NSE/Nifty 50 equity research; routes "
                "analysis, forecasting, sentiment, and recommendation requests to specialists."
            ),
            instruction=ORCHESTRATOR_INSTRUCTION,
            tools=self.tools,
            sub_agents=self.sub_agents,
        )
        self.session_service = session_service or InMemorySessionService()
        self.runner = Runner(
            agent=self.agent,
            app_name=self.app_name,
            session_service=self.session_service,
        )

    async def run_query(
        self,
        user_query: str,
        user_id: str = "default_user",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute a natural-language user query through the ADK Runner asynchronously."""
        if not user_query or not user_query.strip():
            return {"status": "error", "error": "Query must be a non-empty string."}

        sid = session_id or f"session_{uuid.uuid4().hex[:12]}"
        try:
            existing = await self.session_service.get_session(
                app_name=self.app_name,
                user_id=user_id,
                session_id=sid,
            )
            if existing is None:
                await self.session_service.create_session(
                    app_name=self.app_name,
                    user_id=user_id,
                    session_id=sid,
                )

            message = types.Content(
                role="user",
                parts=[types.Part(text=user_query)],
            )
            response_chunks: list[str] = []
            agents_invoked: list[str] = []

            async for event in self.runner.run_async(
                user_id=user_id,
                session_id=sid,
                new_message=message,
            ):
                author = getattr(event, "author", None)
                if author and author != "user" and author not in agents_invoked:
                    agents_invoked.append(author)

                content = getattr(event, "content", None)
                if content and getattr(content, "parts", None):
                    for part in content.parts:
                        text = getattr(part, "text", None)
                        if text and event.is_final_response():
                            response_chunks.append(text)

            return {
                "status": "success",
                "session_id": sid,
                "user_id": user_id,
                "response": "\n".join(response_chunks).strip(),
                "agents_invoked": agents_invoked,
            }
        except Exception as exc:
            logger.exception("Error running orchestrator query: %s", user_query)
            return {
                "status": "error",
                "session_id": sid,
                "user_id": user_id,
                "error": str(exc),
            }


# ADK CLI (`adk web` / `adk run`) standard root_agent entry point.
# Built with dedicated sub-agent instances so `StockMarketOrchestrator()` can
# still bind the shared module-level sub-agent exports cleanly.
root_agent: Agent = create_orchestrator_agent(use_shared_sub_agents=False)

__all__ = [
    "ORCHESTRATOR_INSTRUCTION",
    "StockMarketOrchestrator",
    "analysis_agent",
    "analyze_news_sentiment",
    "create_orchestrator_agent",
    "forecast_agent",
    "generate_recommendation",
    "get_forecast_summary",
    "get_fundamental_data",
    "get_market_mood",
    "get_risk_assessment",
    "get_stock_data",
    "get_technical_indicators",
    "recommendation_agent",
    "resolve_nifty50_symbol",
    "resolve_nifty50_symbol_tool",
    "root_agent",
    "run_timesfm_forecast",
    "sentiment_agent",
]
