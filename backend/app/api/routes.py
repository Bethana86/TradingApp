"""FastAPI REST and WebSocket endpoints for NSE Nifty 50 analysis."""

import asyncio
import importlib
import inspect
import json
import logging
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect, status

if __package__:
    from ..config import Settings, get_settings
    from ..models.schemas import (
        AgentMessage,
        AnalysisResult,
        BatchIngestionResult,
        ForecastResult,
        MarketSummary,
        Recommendation,
        SentimentResult,
        StockHistory,
        StockInfo,
    )
else:
    from config import Settings, get_settings
    from models.schemas import (
        AgentMessage,
        AnalysisResult,
        BatchIngestionResult,
        ForecastResult,
        MarketSummary,
        Recommendation,
        SentimentResult,
        StockHistory,
        StockInfo,
    )

logger = logging.getLogger(__name__)

router = APIRouter()


def _load_service(module_name: str, class_name: str) -> type[Any] | None:
    """Load a service class from ``services.<module_name>`` when available.

    Supports both package-qualified execution (``uvicorn app.main:app``) and
    direct module execution from inside ``backend/app``. Genuine dependency
    errors inside an existing service module are re-raised rather than masked.
    """
    root_pkg = __package__.rsplit(".", 1)[0] if __package__ else ""
    candidates = (
        [f"{root_pkg}.services.{module_name}", f"services.{module_name}"]
        if root_pkg
        else [f"services.{module_name}"]
    )
    for target in candidates:
        try:
            module = importlib.import_module(target)
            return getattr(module, class_name)
        except ModuleNotFoundError as exc:
            if exc.name and (exc.name == target or target.startswith(f"{exc.name}.")):
                continue
            raise
        except AttributeError:
            logger.warning("Service class %s not found in module %s", class_name, target)
            return None
    return None


MarketDataService = _load_service("market_data", "MarketDataService")
ForecastService = _load_service("forecast_service", "ForecastService")
AnalysisService = _load_service("analysis_service", "AnalysisService")
SentimentService = _load_service("sentiment_service", "SentimentService")
RecommendationService = _load_service("recommendation_service", "RecommendationService")
IngestionService = _load_service("ingestion_service", "IngestionService")
AgentService = _load_service("agent_service", "AgentService")


def _require_service(service_cls: type[Any] | None, service_label: str) -> Any:
    """Instantiate a service class or raise HTTP 503 if not yet implemented."""
    if service_cls is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"{service_label} is not available.",
        )
    return service_cls()


async def _call_service(method: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Invoke a sync or async service method without blocking the event loop."""
    if inspect.iscoroutinefunction(method):
        return await method(*args, **kwargs)
    result = await asyncio.to_thread(method, *args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


def _validate_nifty50_symbol(symbol: str, settings: Settings) -> str:
    """Normalize and validate that ``symbol`` belongs to Nifty 50."""
    try:
        return settings.normalize_nifty50_symbol(symbol)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/api/stocks",
    response_model=list[StockInfo],
    tags=["stocks"],
    summary="List all Nifty 50 stocks with current market info",
)
async def list_stocks() -> list[StockInfo]:
    """Return current price, change percentage, and metadata for all Nifty 50 stocks."""
    try:
        service = _require_service(MarketDataService, "Market data service")
        return await _call_service(service.get_all_stocks)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list Nifty 50 stocks")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch Nifty 50 stocks: {exc}",
        ) from exc


@router.get(
    "/api/stocks/{symbol}",
    response_model=StockHistory,
    tags=["stocks"],
    summary="Get detailed stock data with price history",
)
async def get_stock_detail(
    symbol: str,
    period: str = Query(default="1y", description="Historical lookback period (e.g., 3mo, 6mo, 1y, 2y)"),
) -> StockHistory:
    """Return historical OHLCV price data for a specific Nifty 50 stock."""
    settings = get_settings()
    normalized = _validate_nifty50_symbol(symbol, settings)
    try:
        service = _require_service(MarketDataService, "Market data service")
        return await _call_service(service.get_stock_history, normalized, period=period)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to fetch stock history for %s", normalized)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch stock data for {normalized}: {exc}",
        ) from exc


@router.get(
    "/api/stocks/{symbol}/prices",
    response_model=StockHistory,
    tags=["stocks"],
    summary="Get historical OHLCV prices for a Nifty 50 stock",
)
async def get_stock_prices(
    symbol: str,
    period: str = Query(default="1y", description="Historical lookback period (e.g., 3mo, 6mo, 1y, 2y)"),
) -> StockHistory:
    """Alias for ``/api/stocks/{symbol}`` returning historical OHLCV bars."""
    return await get_stock_detail(symbol=symbol, period=period)


@router.get(
    "/api/stocks/{symbol}/forecast",
    response_model=ForecastResult,
    tags=["forecast"],
    summary="Get 12-week price forecast for a Nifty 50 stock",
)
async def get_stock_forecast(
    symbol: str,
    horizon_days: int | None = Query(
        default=None,
        ge=7,
        le=365,
        description="Forecast horizon in calendar days (defaults to configured 84-day horizon)",
    ),
) -> ForecastResult:
    """Return a 12-week (or custom horizon) probabilistic price forecast."""
    settings = get_settings()
    normalized = _validate_nifty50_symbol(symbol, settings)
    target_horizon = horizon_days or settings.FORECAST_HORIZON_DAYS
    try:
        service = _require_service(ForecastService, "Forecast service")
        return await _call_service(service.generate_forecast, normalized, horizon_days=target_horizon)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to generate forecast for %s", normalized)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate forecast for {normalized}: {exc}",
        ) from exc


@router.get(
    "/api/stocks/{symbol}/analysis",
    response_model=AnalysisResult,
    tags=["analysis"],
    summary="Get technical analysis for a Nifty 50 stock",
)
async def get_stock_analysis(symbol: str) -> AnalysisResult:
    """Compute technical indicators, support/resistance levels, and trend summary."""
    settings = get_settings()
    normalized = _validate_nifty50_symbol(symbol, settings)
    try:
        service = _require_service(AnalysisService, "Technical analysis service")
        return await _call_service(service.analyze_stock, normalized)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to run technical analysis for %s", normalized)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to analyze {normalized}: {exc}",
        ) from exc


@router.get(
    "/api/stocks/{symbol}/sentiment",
    response_model=SentimentResult,
    tags=["sentiment"],
    summary="Get news and market sentiment analysis for a Nifty 50 stock",
)
async def get_stock_sentiment(symbol: str) -> SentimentResult:
    """Fetch recent news headlines and score market sentiment for a stock."""
    settings = get_settings()
    normalized = _validate_nifty50_symbol(symbol, settings)
    try:
        service = _require_service(SentimentService, "Sentiment analysis service")
        return await _call_service(service.analyze_sentiment, normalized)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to compute sentiment for %s", normalized)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to analyze sentiment for {normalized}: {exc}",
        ) from exc


@router.get(
    "/api/stocks/{symbol}/recommendation",
    response_model=Recommendation,
    tags=["recommendation"],
    summary="Get AI trading recommendation for a Nifty 50 stock",
)
async def get_stock_recommendation(symbol: str) -> Recommendation:
    """Synthesize technicals, forecast, and sentiment into an AI recommendation."""
    settings = get_settings()
    normalized = _validate_nifty50_symbol(symbol, settings)
    try:
        service = _require_service(RecommendationService, "Recommendation service")
        return await _call_service(service.get_recommendation, normalized)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to generate recommendation for %s", normalized)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate recommendation for {normalized}: {exc}",
        ) from exc


@router.get(
    "/api/recommendations",
    response_model=list[Recommendation],
    tags=["recommendation"],
    summary="Get AI trading recommendations across Nifty 50 stocks",
)
async def list_recommendations(
    limit: int = Query(default=15, ge=1, le=50, description="Number of stocks to evaluate"),
) -> list[Recommendation]:
    """Return synthesized AI trading recommendations across Nifty 50 constituents."""
    try:
        service = _require_service(RecommendationService, "Recommendation service")
        return await _call_service(service.get_all_recommendations, limit=limit)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list Nifty 50 recommendations")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate recommendations: {exc}",
        ) from exc


@router.post(
    "/api/batch/ingest",
    response_model=BatchIngestionResult,
    tags=["batch"],
    summary="Trigger batch market data ingestion into BigQuery",
)
async def trigger_batch_ingestion() -> BatchIngestionResult:
    """Trigger ingestion of latest Nifty 50 market prices and metadata."""
    try:
        service = _require_service(IngestionService, "Batch ingestion service")
        return await _call_service(service.ingest_all)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Batch data ingestion failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Batch ingestion failed: {exc}",
        ) from exc


@router.get(
    "/api/dashboard/summary",
    response_model=MarketSummary,
    tags=["dashboard"],
    summary="Get overall Nifty 50 market summary",
)
async def get_dashboard_summary() -> MarketSummary:
    """Return Nifty 50 index snapshot, top movers, sector performance, and sentiment."""
    try:
        service = _require_service(MarketDataService, "Market data service")
        return await _call_service(service.get_market_summary)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to build dashboard market summary")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch market summary: {exc}",
        ) from exc


def _extract_user_message(raw_payload: str) -> str:
    """Extract user prompt text from either plain text or JSON WebSocket frames."""
    try:
        parsed = json.loads(raw_payload)
        if isinstance(parsed, dict):
            for key in ("content", "message", "query", "prompt"):
                value = parsed.get(key)
                if isinstance(value, str):
                    return value.strip()
        if isinstance(parsed, str):
            return parsed.strip()
    except json.JSONDecodeError:
        pass
    return raw_payload.strip()


@router.websocket("/ws/agent")
async def agent_websocket(websocket: WebSocket) -> None:
    """Interactive WebSocket endpoint backed by the Google ADK trading agent."""
    await websocket.accept()
    session_id = websocket.query_params.get("session_id") or uuid4().hex
    logger.info("Agent WebSocket connected (session_id=%s)", session_id)

    try:
        agent_service = AgentService() if AgentService is not None else None
    except Exception as exc:
        logger.exception("Failed to initialize AgentService (session_id=%s)", session_id)
        error_msg = AgentMessage(
            role="system",
            content=f"Failed to initialize ADK agent service: {exc}",
        )
        await websocket.send_text(error_msg.model_dump_json())
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        return

    try:
        while True:
            raw_data = await websocket.receive_text()
            user_text = _extract_user_message(raw_data)
            if not user_text:
                reply = AgentMessage(
                    role="system",
                    content="Please provide a non-empty message for the NiftyAI agent.",
                )
                await websocket.send_text(reply.model_dump_json())
                continue

            if agent_service is None:
                reply = AgentMessage(
                    role="system",
                    content="ADK agent service is not configured yet.",
                )
                await websocket.send_text(reply.model_dump_json())
                continue

            try:
                response = await _call_service(
                    agent_service.chat,
                    user_text,
                    session_id=session_id,
                )
                if isinstance(response, AgentMessage):
                    outgoing = response
                elif isinstance(response, dict):
                    outgoing = AgentMessage(**response)
                else:
                    outgoing = AgentMessage(role="assistant", content=str(response))
                await websocket.send_text(outgoing.model_dump_json())
            except Exception as exc:
                logger.exception("Error processing agent message (session_id=%s)", session_id)
                error_reply = AgentMessage(
                    role="system",
                    content=f"Agent error: {exc}",
                )
                await websocket.send_text(error_reply.model_dump_json())
    except WebSocketDisconnect:
        logger.info("Agent WebSocket disconnected (session_id=%s)", session_id)
    except Exception:
        logger.exception("Unexpected error in agent WebSocket (session_id=%s)", session_id)
        try:
            await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        except Exception:
            pass
