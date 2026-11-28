"""Pydantic v2 domain and API data schemas for NiftyAI."""

from datetime import date as DateType
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

DEFAULT_DISCLAIMER = (
    "This AI-generated analysis is for informational and educational purposes only "
    "and does not constitute SEBI-registered investment advice. Consult a qualified "
    "financial advisor before making any trading or investment decisions."
)


def _utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def _coerce_date(value: DateType | datetime | str) -> DateType:
    """Coerce date, datetime, or ISO date/datetime strings into a ``date`` object."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, DateType):
        return value
    if isinstance(value, str):
        text = value.strip()
        if "T" in text or " " in text:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        return DateType.fromisoformat(text)
    raise TypeError(f"Unsupported date value: {value!r}")


class StockInfo(BaseModel):
    """Summary quote and metadata for a Nifty 50 stock."""

    symbol: str = Field(..., description="Yahoo Finance NSE ticker (e.g., RELIANCE.NS)")
    name: str = Field(..., description="Company name")
    sector: str = Field(default="Unknown", description="Industry sector")
    current_price: float = Field(..., ge=0.0, description="Latest traded price in INR")
    change_percent: float = Field(..., description="Daily percentage price change")
    volume: int = Field(..., ge=0, description="Trading volume")
    market_cap: float | None = Field(default=None, ge=0.0, description="Market capitalization in INR")


class StockPrice(BaseModel):
    """Single OHLCV price bar for a trading session."""

    date: DateType = Field(..., description="Trading session date")
    open: float = Field(..., ge=0.0)
    high: float = Field(..., ge=0.0)
    low: float = Field(..., ge=0.0)
    close: float = Field(..., ge=0.0)
    adj_close: float = Field(..., ge=0.0)
    volume: int = Field(..., ge=0)

    @field_validator("date", mode="before")
    @classmethod
    def _validate_date(cls, value: DateType | datetime | str) -> DateType:
        return _coerce_date(value)


class StockHistory(BaseModel):
    """Historical OHLCV time series for a single Nifty 50 stock."""

    symbol: str
    name: str
    prices: list[StockPrice] = Field(default_factory=list)


class ForecastPoint(BaseModel):
    """Single predicted price horizon point with 80% and 95% confidence intervals."""

    date: DateType
    predicted_close: float = Field(..., ge=0.0)
    lower_bound_80: float = Field(..., ge=0.0)
    upper_bound_80: float = Field(..., ge=0.0)
    lower_bound_95: float = Field(..., ge=0.0)
    upper_bound_95: float = Field(..., ge=0.0)

    @field_validator("date", mode="before")
    @classmethod
    def _validate_date(cls, value: DateType | datetime | str) -> DateType:
        return _coerce_date(value)


class ForecastResult(BaseModel):
    """Multi-day price forecast output for a Nifty 50 stock."""

    symbol: str
    name: str
    generated_at: datetime = Field(default_factory=_utc_now)
    horizon_days: int = Field(default=84, ge=1)
    forecast_points: list[ForecastPoint] = Field(default_factory=list)
    model_info: dict[str, Any] | str = Field(default_factory=dict)


class TechnicalIndicator(BaseModel):
    """Computed technical indicator value and directional trading signal."""

    name: str
    value: float | str
    signal: Literal["bullish", "bearish", "neutral"]

    @field_validator("signal", mode="before")
    @classmethod
    def _normalize_signal(cls, value: str) -> str:
        return value.strip().lower() if isinstance(value, str) else value


class AnalysisResult(BaseModel):
    """Technical analysis report with indicators, key price levels, and trend."""

    symbol: str
    name: str
    technical_indicators: list[TechnicalIndicator] = Field(default_factory=list)
    support_levels: list[float] = Field(default_factory=list)
    resistance_levels: list[float] = Field(default_factory=list)
    trend: str
    summary: str


class SentimentItem(BaseModel):
    """Individual news or market headline with sentiment polarity score."""

    source: str
    headline: str
    sentiment: str
    score: float = Field(..., ge=-1.0, le=1.0)
    published_at: datetime | str


class SentimentResult(BaseModel):
    """Aggregated sentiment analysis for a Nifty 50 stock."""

    symbol: str
    name: str
    overall_sentiment: str
    overall_score: float = Field(..., ge=-1.0, le=1.0)
    items: list[SentimentItem] = Field(default_factory=list)


class Recommendation(BaseModel):
    """AI-generated trade recommendation combining technical, forecast, and sentiment signals."""

    symbol: str
    name: str
    action: Literal["BUY", "SELL", "HOLD"]
    confidence: float = Field(..., ge=0.0, le=100.0)
    target_price: float = Field(..., gt=0.0)
    stop_loss: float = Field(..., gt=0.0)
    risk_level: str
    reasoning: str
    disclaimer: str = Field(default=DEFAULT_DISCLAIMER)

    @field_validator("action", mode="before")
    @classmethod
    def _normalize_action(cls, value: str) -> str:
        return value.strip().upper() if isinstance(value, str) else value


class MarketSummary(BaseModel):
    """Overall Nifty 50 market breadth, movers, and sector performance snapshot."""

    timestamp: datetime = Field(default_factory=_utc_now)
    nifty50_value: float = Field(..., ge=0.0)
    nifty50_change: float
    top_gainers: list[StockInfo] = Field(default_factory=list)
    top_losers: list[StockInfo] = Field(default_factory=list)
    sector_performance: dict[str, float] = Field(default_factory=dict)
    market_sentiment: str


class AgentMessage(BaseModel):
    """Message payload exchanged over the ADK agent WebSocket channel."""

    role: Literal["user", "assistant", "system", "tool"] | str
    content: str
    timestamp: datetime = Field(default_factory=_utc_now)


class BatchIngestionResult(BaseModel):
    """Execution summary returned after triggering market data batch ingestion."""

    status: str
    stocks_updated: int = Field(..., ge=0)
    errors: list[str] = Field(default_factory=list)
    duration_seconds: float = Field(..., ge=0.0)
