"""Market data service providing Nifty 50 quotes, historical OHLCV, and market summary."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from .cache_service import cache_service
from .data_ingestion import DataIngestionService
from .observability import get_logger
from .sentiment_service import SentimentService

try:
    import yfinance as yf
except ImportError:  # pragma: no cover
    yf = None  # type: ignore[assignment]

try:
    from ..config import NIFTY50_SYMBOLS, get_settings
    from ..models.schemas import MarketSummary, StockHistory, StockInfo, StockPrice
except (ImportError, ValueError):
    from config import NIFTY50_SYMBOLS, get_settings  # type: ignore[no-redef]
    from models.schemas import MarketSummary, StockHistory, StockInfo, StockPrice  # type: ignore[no-redef]

logger = get_logger(__name__)

# Sector mapping for Nifty 50 constituents
NIFTY50_SECTORS: dict[str, str] = {
    "RELIANCE.NS": "Energy",
    "ONGC.NS": "Energy",
    "BPCL.NS": "Energy",
    "NTPC.NS": "Utilities",
    "POWERGRID.NS": "Utilities",
    "COALINDIA.NS": "Energy",
    "TCS.NS": "IT",
    "INFY.NS": "IT",
    "HCLTECH.NS": "IT",
    "WIPRO.NS": "IT",
    "TECHM.NS": "IT",
    "LTIM.NS": "IT",
    "HDFCBANK.NS": "Banking & Finance",
    "ICICIBANK.NS": "Banking & Finance",
    "KOTAKBANK.NS": "Banking & Finance",
    "AXISBANK.NS": "Banking & Finance",
    "SBIN.NS": "Banking & Finance",
    "INDUSINDBK.NS": "Banking & Finance",
    "BAJFINANCE.NS": "Banking & Finance",
    "BAJAJFINSV.NS": "Banking & Finance",
    "SBILIFE.NS": "Banking & Finance",
    "HDFCLIFE.NS": "Banking & Finance",
    "SHRIRAMFIN.NS": "Banking & Finance",
    "HINDUNILVR.NS": "FMCG",
    "ITC.NS": "FMCG",
    "NESTLEIND.NS": "FMCG",
    "TATACONSUM.NS": "FMCG",
    "BRITANNIA.NS": "FMCG",
    "MARUTI.NS": "Automobile",
    "TATAMOTORS.NS": "Automobile",
    "M&M.NS": "Automobile",
    "EICHERMOT.NS": "Automobile",
    "HEROMOTOCO.NS": "Automobile",
    "BAJAJ-AUTO.NS": "Automobile",
    "SUNPHARMA.NS": "Healthcare",
    "CIPLA.NS": "Healthcare",
    "DRREDDY.NS": "Healthcare",
    "APOLLOHOSP.NS": "Healthcare",
    "DIVISLAB.NS": "Healthcare",
    "TATASTEEL.NS": "Metals & Mining",
    "JSWSTEEL.NS": "Metals & Mining",
    "HINDALCO.NS": "Metals & Mining",
    "ADANIENT.NS": "Metals & Mining",
    "LT.NS": "Infrastructure",
    "ADANIPORTS.NS": "Infrastructure",
    "ULTRACEMCO.NS": "Materials",
    "GRASIM.NS": "Materials",
    "ASIANPAINT.NS": "Consumer Durables",
    "TITAN.NS": "Consumer Durables",
    "BHARTIARTL.NS": "Telecom",
}


class MarketDataService:
    """Service for retrieving Nifty 50 stock quotes, price history, and market summaries."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.ingestion = DataIngestionService()
        self.sentiment = SentimentService()

    def _fetch_batch_quotes_sync(self) -> list[StockInfo]:
        """Fetch latest quote snapshots for all Nifty 50 symbols via yfinance."""
        if yf is None:
            raise RuntimeError("yfinance is required to fetch market data.")

        symbols = list(self.settings.NIFTY50_SYMBOLS.keys())
        df = yf.download(
            tickers=" ".join(symbols),
            period="5d",
            interval="1d",
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=True,
        )

        stocks: list[StockInfo] = []
        multi_index = isinstance(df.columns, pd.MultiIndex)

        for sym in symbols:
            name = self.settings.NIFTY50_SYMBOLS.get(sym, sym.replace(".NS", ""))
            sector = NIFTY50_SECTORS.get(sym, "Equities")
            try:
                sub = df[sym].dropna(subset=["Close"]) if multi_index and sym in df.columns.get_level_values(0) else pd.DataFrame()
                if sub.empty:
                    continue
                latest_close = float(sub["Close"].iloc[-1])
                prev_close = float(sub["Close"].iloc[-2]) if len(sub) >= 2 else latest_close
                change_pct = ((latest_close - prev_close) / prev_close * 100.0) if prev_close else 0.0
                vol = int(sub["Volume"].iloc[-1]) if "Volume" in sub and pd.notna(sub["Volume"].iloc[-1]) else 0

                stocks.append(
                    StockInfo(
                        symbol=sym,
                        name=name,
                        sector=sector,
                        current_price=round(latest_close, 2),
                        change_percent=round(change_pct, 2),
                        volume=max(0, vol),
                        market_cap=None,
                    )
                )
            except Exception as exc:
                logger.debug("Skipping quote extraction for %s: %s", sym, exc)

        return stocks

    async def get_all_stocks(self) -> list[StockInfo]:
        """Return cached or freshly fetched quotes for all Nifty 50 stocks."""
        cache_key = "market_data:all_stocks"
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

        stocks = await asyncio.to_thread(self._fetch_batch_quotes_sync)
        cache_service.set(cache_key, stocks, ttl=self.settings.CACHE_TTL_SECONDS)
        return stocks

    async def get_stock_history(self, symbol: str, period: str = "1y") -> StockHistory:
        """Return historical OHLCV bars for a single Nifty 50 stock."""
        normalized = self.settings.normalize_nifty50_symbol(symbol)
        cache_key = f"market_data:history:{normalized}:{period}"
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

        df = await self.ingestion.fetch_stock_data(normalized, period=period)
        if df is None or df.empty:
            raise ValueError(f"No historical price data found for {normalized}")

        prices: list[StockPrice] = []
        for _, row in df.iterrows():
            raw_date = row.get("date")
            if raw_date is None:
                continue
            prices.append(
                StockPrice(
                    date=raw_date,
                    open=round(float(row["open"]), 2),
                    high=round(float(row["high"]), 2),
                    low=round(float(row["low"]), 2),
                    close=round(float(row["close"]), 2),
                    adj_close=round(float(row.get("adj_close", row["close"])), 2),
                    volume=max(0, int(row.get("volume", 0) or 0)),
                )
            )

        history = StockHistory(
            symbol=normalized,
            name=self.settings.NIFTY50_SYMBOLS.get(normalized, normalized.replace(".NS", "")),
            prices=prices,
        )
        cache_service.set(cache_key, history, ttl=self.settings.CACHE_TTL_SECONDS)
        return history

    def _fetch_nifty_index_sync(self) -> tuple[float, float]:
        """Fetch current Nifty 50 index level and daily percent change."""
        if yf is None:
            return 0.0, 0.0
        try:
            hist = yf.Ticker("^NSEI").history(period="5d")
            if hist is not None and not hist.empty:
                latest = float(hist["Close"].iloc[-1])
                prev = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else latest
                pct = ((latest - prev) / prev * 100.0) if prev else 0.0
                return round(latest, 2), round(pct, 2)
        except Exception as exc:
            logger.warning("Failed to fetch ^NSEI index quote: %s", exc)
        return 0.0, 0.0

    async def get_market_summary(self) -> MarketSummary:
        """Build overall Nifty 50 market breadth, movers, sector performance, and sentiment."""
        cache_key = "market_data:summary"
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

        stocks_task = self.get_all_stocks()
        index_task = asyncio.to_thread(self._fetch_nifty_index_sync)
        sentiment_task = self.sentiment.get_market_sentiment()

        stocks, (nifty_val, nifty_chg), mood = await asyncio.gather(
            stocks_task, index_task, sentiment_task
        )

        sorted_by_change = sorted(stocks, key=lambda s: s.change_percent, reverse=True)
        top_gainers = sorted_by_change[:5]
        top_losers = sorted(stocks, key=lambda s: s.change_percent)[:5]

        sector_buckets: dict[str, list[float]] = {}
        for s in stocks:
            sector_buckets.setdefault(s.sector, []).append(s.change_percent)
        sector_perf = {
            sector: round(sum(vals) / len(vals), 2)
            for sector, vals in sector_buckets.items()
            if vals
        }

        overall_mood = str(mood.get("overall_sentiment", "neutral")) if isinstance(mood, dict) else "neutral"

        summary = MarketSummary(
            timestamp=datetime.now(timezone.utc),
            nifty50_value=nifty_val,
            nifty50_change=nifty_chg,
            top_gainers=top_gainers,
            top_losers=top_losers,
            sector_performance=sector_perf,
            market_sentiment=overall_mood,
        )
        cache_service.set(cache_key, summary, ttl=self.settings.CACHE_TTL_SECONDS)
        return summary
