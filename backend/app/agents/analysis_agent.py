"""Stock Analysis Agent for Indian NSE/Nifty 50 equities.

Provides Google ADK agent and asynchronous FunctionTools for fetching live
market quotes, computing technical indicators (RSI, MACD, Bollinger Bands,
SMA, EMA), and retrieving fundamental valuation metrics via yfinance.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import math
from typing import Any

from google.adk.agents import Agent
from google.adk.tools import FunctionTool
import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:  # pragma: no cover - handled gracefully at runtime
    yf = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

MODEL_NAME = "gemini-2.5-flash"

# Common NSE Nifty 50 symbol -> company name mapping for query enrichment and aliases
NIFTY_50_COMPANIES: dict[str, str] = {
    "ADANIENT": "Adani Enterprises",
    "ADANIPORTS": "Adani Ports and Special Economic Zone",
    "APOLLOHOSP": "Apollo Hospitals Enterprise",
    "ASIANPAINT": "Asian Paints",
    "AXISBANK": "Axis Bank",
    "BAJAJ-AUTO": "Bajaj Auto",
    "BAJFINANCE": "Bajaj Finance",
    "BAJAJFINSV": "Bajaj Finserv",
    "BEL": "Bharat Electronics",
    "BHARTIARTL": "Bharti Airtel",
    "BPCL": "Bharat Petroleum Corporation",
    "BRITANNIA": "Britannia Industries",
    "CIPLA": "Cipla",
    "COALINDIA": "Coal India",
    "DRREDDY": "Dr. Reddy's Laboratories",
    "EICHERMOT": "Eicher Motors",
    "ETERNAL": "Eternal (Zomato)",
    "GRASIM": "Grasim Industries",
    "HCLTECH": "HCL Technologies",
    "HDFCBANK": "HDFC Bank",
    "HDFCLIFE": "HDFC Life Insurance",
    "HEROMOTOCO": "Hero MotoCorp",
    "HINDALCO": "Hindalco Industries",
    "HINDUNILVR": "Hindustan Unilever",
    "ICICIBANK": "ICICI Bank",
    "INDUSINDBK": "IndusInd Bank",
    "INFY": "Infosys",
    "ITC": "ITC Limited",
    "JIOFIN": "Jio Financial Services",
    "JSWSTEEL": "JSW Steel",
    "KOTAKBANK": "Kotak Mahindra Bank",
    "LT": "Larsen & Toubro",
    "M&M": "Mahindra & Mahindra",
    "MARUTI": "Maruti Suzuki India",
    "NESTLEIND": "Nestle India",
    "NTPC": "NTPC Limited",
    "ONGC": "Oil and Natural Gas Corporation",
    "POWERGRID": "Power Grid Corporation of India",
    "RELIANCE": "Reliance Industries",
    "SBILIFE": "SBI Life Insurance",
    "SBIN": "State Bank of India",
    "SHRIRAMFIN": "Shriram Finance",
    "SUNPHARMA": "Sun Pharmaceutical Industries",
    "TATACONSUM": "Tata Consumer Products",
    "TATAMOTORS": "Tata Motors",
    "TATASTEEL": "Tata Steel",
    "TCS": "Tata Consultancy Services",
    "TECHM": "Tech Mahindra",
    "TITAN": "Titan Company",
    "TRENT": "Trent Limited",
    "ULTRACEMCO": "UltraTech Cement",
    "WIPRO": "Wipro",
}

INDEX_ALIASES: dict[str, str] = {
    "NIFTY": "^NSEI",
    "NIFTY50": "^NSEI",
    "NIFTY 50": "^NSEI",
    "NIFTYBANK": "^NSEBANK",
    "BANKNIFTY": "^NSEBANK",
    "BANK NIFTY": "^NSEBANK",
    "SENSEX": "^BSESN",
}


def normalize_nse_symbol(symbol: str) -> tuple[str, str]:
    """Normalize an Indian equity or index ticker to (clean_symbol, yf_symbol).

    Examples:
        "reliance" -> ("RELIANCE", "RELIANCE.NS")
        "TCS.NS" -> ("TCS", "TCS.NS")
        "INFY.BO" -> ("INFY", "INFY.BO")
        "NIFTY 50" -> ("^NSEI", "^NSEI")
    """
    if not symbol or not isinstance(symbol, str):
        raise ValueError("Stock symbol must be a non-empty string.")

    cleaned = symbol.strip().upper()
    if not cleaned:
        raise ValueError("Stock symbol must be a non-empty string.")

    if cleaned in INDEX_ALIASES:
        idx_symbol = INDEX_ALIASES[cleaned]
        return idx_symbol, idx_symbol

    if cleaned.startswith("^"):
        return cleaned, cleaned

    if cleaned.endswith(".NS") or cleaned.endswith(".BO"):
        base_symbol = cleaned.rsplit(".", 1)[0]
        return base_symbol, cleaned

    return cleaned, f"{cleaned}.NS"


def _require_yfinance() -> Any:
    """Return the yfinance module or raise a clear RuntimeError if missing."""
    global yf
    if yf is None:
        try:
            import yfinance as _yf

            yf = _yf
        except ImportError as exc:
            raise RuntimeError(
                "yfinance is required for market data retrieval. "
                "Install it with `pip install yfinance`."
            ) from exc
    return yf


def _safe_float(value: Any, decimals: int = 2) -> float | None:
    """Convert numeric values safely to rounded Python floats for JSON output."""
    if value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(numeric) or math.isinf(numeric):
        return None
    return round(numeric, decimals)


def _safe_int(value: Any) -> int | None:
    """Convert numeric values safely to Python int for JSON output."""
    if value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(numeric) or math.isinf(numeric):
        return None
    return int(round(numeric))


def _prepare_history_df(history: pd.DataFrame) -> pd.DataFrame:
    """Normalize OHLCV DataFrame columns and index ordering."""
    if history is None or history.empty:
        return pd.DataFrame()
    df = history.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.sort_index()
    for col in ("Open", "High", "Low", "Close", "Volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["Close"])


def _fetch_stock_data_sync(symbol: str) -> dict[str, Any]:
    """Synchronous worker to fetch current stock data from Yahoo Finance."""
    yf_mod = _require_yfinance()
    clean_symbol, yf_symbol = normalize_nse_symbol(symbol)
    ticker = yf_mod.Ticker(yf_symbol)

    hist = _prepare_history_df(ticker.history(period="5d", interval="1d"))
    info: dict[str, Any] = {}
    try:
        raw_info = ticker.info
        if isinstance(raw_info, dict):
            info = raw_info
    except Exception as exc:  # pragma: no cover - external network variance
        logger.debug("Unable to fetch full .info for %s: %s", yf_symbol, exc)

    fast_info: dict[str, Any] = {}
    try:
        fi = ticker.fast_info
        if fi is not None:
            fast_info = {
                "last_price": getattr(fi, "last_price", None),
                "previous_close": getattr(fi, "previous_close", None),
                "open": getattr(fi, "open", None),
                "day_high": getattr(fi, "day_high", None),
                "day_low": getattr(fi, "day_low", None),
                "year_high": getattr(fi, "year_high", None),
                "year_low": getattr(fi, "year_low", None),
                "last_volume": getattr(fi, "last_volume", None),
                "market_cap": getattr(fi, "market_cap", None),
                "currency": getattr(fi, "currency", None),
            }
    except Exception as exc:  # pragma: no cover - external network variance
        logger.debug("Unable to fetch fast_info for %s: %s", yf_symbol, exc)

    if hist.empty and fast_info.get("last_price") is None and info.get("regularMarketPrice") is None:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": f"No market data found for symbol '{yf_symbol}'. Verify the NSE ticker.",
        }

    latest_row = hist.iloc[-1] if not hist.empty else None
    prev_row = hist.iloc[-2] if len(hist) >= 2 else None

    current_price = (
        fast_info.get("last_price")
        or info.get("currentPrice")
        or info.get("regularMarketPrice")
        or (latest_row["Close"] if latest_row is not None else None)
    )
    previous_close = (
        fast_info.get("previous_close")
        or info.get("previousClose")
        or info.get("regularMarketPreviousClose")
        or (prev_row["Close"] if prev_row is not None else None)
    )

    change = None
    change_percent = None
    if current_price is not None and previous_close not in (None, 0):
        change = float(current_price) - float(previous_close)
        change_percent = (change / float(previous_close)) * 100.0

    exchange = "BSE" if yf_symbol.endswith(".BO") else "NSE"
    company_name = (
        info.get("longName")
        or info.get("shortName")
        or NIFTY_50_COMPANIES.get(clean_symbol)
        or clean_symbol
    )
    market_cap = fast_info.get("market_cap") or info.get("marketCap")

    return {
        "status": "success",
        "symbol": clean_symbol,
        "yf_symbol": yf_symbol,
        "company_name": company_name,
        "exchange": exchange,
        "currency": fast_info.get("currency") or info.get("currency") or "INR",
        "current_price": _safe_float(current_price),
        "previous_close": _safe_float(previous_close),
        "change": _safe_float(change),
        "change_percent": _safe_float(change_percent),
        "open": _safe_float(
            fast_info.get("open")
            or info.get("open")
            or (latest_row["Open"] if latest_row is not None and "Open" in latest_row else None)
        ),
        "day_high": _safe_float(
            fast_info.get("day_high")
            or info.get("dayHigh")
            or (latest_row["High"] if latest_row is not None and "High" in latest_row else None)
        ),
        "day_low": _safe_float(
            fast_info.get("day_low")
            or info.get("dayLow")
            or (latest_row["Low"] if latest_row is not None and "Low" in latest_row else None)
        ),
        "volume": _safe_int(
            fast_info.get("last_volume")
            or info.get("volume")
            or (latest_row["Volume"] if latest_row is not None and "Volume" in latest_row else None)
        ),
        "avg_volume": _safe_int(info.get("averageVolume")),
        "fifty_two_week_high": _safe_float(
            fast_info.get("year_high") or info.get("fiftyTwoWeekHigh")
        ),
        "fifty_two_week_low": _safe_float(
            fast_info.get("year_low") or info.get("fiftyTwoWeekLow")
        ),
        "market_cap": _safe_int(market_cap),
        "market_cap_cr": _safe_float(float(market_cap) / 1e7) if market_cap else None,
        "as_of": (
            hist.index[-1].strftime("%Y-%m-%d")
            if not hist.empty
            else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        ),
    }


def compute_technical_indicators_from_df(
    df: pd.DataFrame, clean_symbol: str, yf_symbol: str
) -> dict[str, Any]:
    """Compute RSI(14), MACD(12,26,9), Bollinger Bands(20,2), SMAs and EMAs.

    Separated as a pure helper so indicator computation is directly testable
    and reusable across live and offline DataFrames.
    """
    prepared = _prepare_history_df(df)
    if len(prepared) < 30:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": (
                f"Insufficient historical bars ({len(prepared)}) for {yf_symbol}; "
                "at least 30 trading days are required."
            ),
        }

    close = prepared["Close"].astype(float)
    latest_close = float(close.iloc[-1])

    # 14-day RSI using pandas Wilder exponential smoothing
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(com=13, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(com=13, min_periods=14, adjust=False).mean()

    latest_avg_gain = avg_gain.iloc[-1]
    latest_avg_loss = avg_loss.iloc[-1]
    if pd.isna(latest_avg_gain) or pd.isna(latest_avg_loss):
        rsi_val = None
    elif latest_avg_loss == 0 and latest_avg_gain == 0:
        rsi_val = 50.0
    elif latest_avg_loss == 0:
        rsi_val = 100.0
    else:
        rs = float(latest_avg_gain) / float(latest_avg_loss)
        rsi_val = 100.0 - (100.0 / (1.0 + rs))

    # MACD: EMA(12) - EMA(26), Signal: EMA(9) of MACD
    ema_12_series = close.ewm(span=12, adjust=False, min_periods=12).mean()
    ema_26_series = close.ewm(span=26, adjust=False, min_periods=26).mean()
    macd_series = ema_12_series - ema_26_series
    macd_signal_series = macd_series.ewm(span=9, adjust=False, min_periods=9).mean()
    macd_hist_series = macd_series - macd_signal_series

    # Bollinger Bands: 20-day SMA +/- 2 std dev
    sma_20_series = close.rolling(window=20, min_periods=20).mean()
    std_20_series = close.rolling(window=20, min_periods=20).std(ddof=0)
    bb_upper_series = sma_20_series + (2.0 * std_20_series)
    bb_lower_series = sma_20_series - (2.0 * std_20_series)

    # Additional SMAs
    sma_50_series = close.rolling(window=50, min_periods=50).mean()
    sma_200_series = close.rolling(window=200, min_periods=200).mean()

    sma_20 = _safe_float(sma_20_series.iloc[-1])
    sma_50 = _safe_float(sma_50_series.iloc[-1])
    sma_200 = _safe_float(sma_200_series.iloc[-1])
    ema_12 = _safe_float(ema_12_series.iloc[-1])
    ema_26 = _safe_float(ema_26_series.iloc[-1])

    macd_val = _safe_float(macd_series.iloc[-1], decimals=4)
    macd_sig = _safe_float(macd_signal_series.iloc[-1], decimals=4)
    macd_hist = _safe_float(macd_hist_series.iloc[-1], decimals=4)

    bb_upper = _safe_float(bb_upper_series.iloc[-1])
    bb_middle = sma_20
    bb_lower = _safe_float(bb_lower_series.iloc[-1])

    bb_percent_b = None
    bb_bandwidth_pct = None
    if bb_upper is not None and bb_lower is not None and bb_middle:
        band_span = bb_upper - bb_lower
        if band_span > 0:
            bb_percent_b = _safe_float((latest_close - bb_lower) / band_span, decimals=4)
        bb_bandwidth_pct = _safe_float((band_span / bb_middle) * 100.0)

    # Interpret signals
    rsi_rounded = _safe_float(rsi_val)
    if rsi_rounded is None:
        rsi_signal = "unavailable"
    elif rsi_rounded >= 70.0:
        rsi_signal = "overbought"
    elif rsi_rounded <= 30.0:
        rsi_signal = "oversold"
    elif rsi_rounded >= 55.0:
        rsi_signal = "bullish_momentum"
    elif rsi_rounded <= 45.0:
        rsi_signal = "bearish_momentum"
    else:
        rsi_signal = "neutral"

    macd_crossover = "neutral"
    if len(macd_series.dropna()) >= 2 and len(macd_signal_series.dropna()) >= 2:
        prev_diff = float(macd_series.iloc[-2] - macd_signal_series.iloc[-2])
        curr_diff = float(macd_series.iloc[-1] - macd_signal_series.iloc[-1])
        if prev_diff <= 0 < curr_diff:
            macd_crossover = "bullish_crossover"
        elif prev_diff >= 0 > curr_diff:
            macd_crossover = "bearish_crossover"
        elif curr_diff > 0:
            macd_crossover = "bullish"
        elif curr_diff < 0:
            macd_crossover = "bearish"

    bb_position = "inside_bands"
    if bb_upper is not None and latest_close > bb_upper:
        bb_position = "above_upper_band"
    elif bb_lower is not None and latest_close < bb_lower:
        bb_position = "below_lower_band"
    elif bb_middle is not None and latest_close >= bb_middle:
        bb_position = "upper_half"
    elif bb_middle is not None:
        bb_position = "lower_half"

    ma_trend = "unknown"
    if sma_50 is not None and sma_200 is not None:
        if latest_close > sma_50 > sma_200:
            ma_trend = "strong_uptrend"
        elif latest_close < sma_50 < sma_200:
            ma_trend = "strong_downtrend"
        elif sma_50 > sma_200:
            ma_trend = "golden_cross_bullish"
        else:
            ma_trend = "death_cross_bearish"
    elif sma_20 is not None:
        ma_trend = "above_sma20" if latest_close > sma_20 else "below_sma20"

    # Composite technical score in [-1.0, 1.0]
    score_components: list[float] = []
    if rsi_rounded is not None:
        if rsi_rounded <= 30.0:
            score_components.append(0.6)
        elif rsi_rounded >= 70.0:
            score_components.append(-0.6)
        else:
            score_components.append((rsi_rounded - 50.0) / 50.0)

    if macd_crossover == "bullish_crossover":
        score_components.append(0.8)
    elif macd_crossover == "bearish_crossover":
        score_components.append(-0.8)
    elif macd_crossover == "bullish":
        score_components.append(0.4)
    elif macd_crossover == "bearish":
        score_components.append(-0.4)

    if sma_20 is not None:
        score_components.append(0.4 if latest_close > sma_20 else -0.4)
    if sma_50 is not None:
        score_components.append(0.5 if latest_close > sma_50 else -0.5)
    if sma_200 is not None:
        score_components.append(0.6 if latest_close > sma_200 else -0.6)

    technical_score = (
        round(float(np.clip(np.mean(score_components), -1.0, 1.0)), 3)
        if score_components
        else 0.0
    )

    return {
        "status": "success",
        "symbol": clean_symbol,
        "yf_symbol": yf_symbol,
        "current_price": _safe_float(latest_close),
        "data_points": int(len(prepared)),
        "as_of": prepared.index[-1].strftime("%Y-%m-%d"),
        "rsi_14": rsi_rounded,
        "rsi_signal": rsi_signal,
        "macd": {
            "macd_line": macd_val,
            "signal_line": macd_sig,
            "histogram": macd_hist,
            "signal": macd_crossover,
        },
        "bollinger_bands": {
            "upper": bb_upper,
            "middle": bb_middle,
            "lower": bb_lower,
            "percent_b": bb_percent_b,
            "bandwidth_percent": bb_bandwidth_pct,
            "position": bb_position,
        },
        "moving_averages": {
            "sma_20": sma_20,
            "sma_50": sma_50,
            "sma_200": sma_200,
            "ema_12": ema_12,
            "ema_26": ema_26,
            "trend": ma_trend,
        },
        "technical_score": technical_score,
    }


def _fetch_technical_indicators_sync(symbol: str) -> dict[str, Any]:
    """Synchronous worker to download history and compute technical indicators."""
    yf_mod = _require_yfinance()
    clean_symbol, yf_symbol = normalize_nse_symbol(symbol)
    ticker = yf_mod.Ticker(yf_symbol)
    hist = ticker.history(period="2y", interval="1d")
    if hist is None or hist.empty:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": f"No historical OHLCV data available for '{yf_symbol}'.",
        }
    return compute_technical_indicators_from_df(hist, clean_symbol, yf_symbol)


def _fetch_fundamental_data_sync(symbol: str) -> dict[str, Any]:
    """Synchronous worker to fetch fundamental metrics from Yahoo Finance."""
    yf_mod = _require_yfinance()
    clean_symbol, yf_symbol = normalize_nse_symbol(symbol)
    ticker = yf_mod.Ticker(yf_symbol)

    try:
        info = ticker.info or {}
    except Exception as exc:
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": f"Failed to fetch fundamental info for '{yf_symbol}': {exc}",
        }

    if not isinstance(info, dict) or (
        info.get("regularMarketPrice") is None
        and info.get("currentPrice") is None
        and info.get("marketCap") is None
        and info.get("trailingPE") is None
    ):
        return {
            "status": "error",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "error": f"No fundamental data available for '{yf_symbol}'.",
        }

    # yfinance may report dividendYield as percentage (e.g. 1.25) or fraction (e.g. 0.0125)
    raw_div_yield = info.get("trailingAnnualDividendYield")
    if raw_div_yield is not None:
        div_yield_pct = _safe_float(float(raw_div_yield) * 100.0)
    else:
        raw_dy = info.get("dividendYield")
        if raw_dy is not None:
            dy_float = float(raw_dy)
            div_yield_pct = _safe_float(dy_float * 100.0 if dy_float < 0.25 else dy_float)
        else:
            div_yield_pct = None

    market_cap = info.get("marketCap")
    roe = info.get("returnOnEquity")
    profit_margins = info.get("profitMargins")
    revenue_growth = info.get("revenueGrowth")

    return {
        "status": "success",
        "symbol": clean_symbol,
        "yf_symbol": yf_symbol,
        "company_name": (
            info.get("longName")
            or info.get("shortName")
            or NIFTY_50_COMPANIES.get(clean_symbol)
            or clean_symbol
        ),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "currency": info.get("currency") or "INR",
        "pe_ratio": _safe_float(info.get("trailingPE")),
        "forward_pe": _safe_float(info.get("forwardPE")),
        "eps": _safe_float(info.get("trailingEps")),
        "forward_eps": _safe_float(info.get("forwardEps")),
        "pb_ratio": _safe_float(info.get("priceToBook")),
        "book_value": _safe_float(info.get("bookValue")),
        "market_cap": _safe_int(market_cap),
        "market_cap_cr": _safe_float(float(market_cap) / 1e7) if market_cap else None,
        "fifty_two_week_high": _safe_float(info.get("fiftyTwoWeekHigh")),
        "fifty_two_week_low": _safe_float(info.get("fiftyTwoWeekLow")),
        "dividend_yield_percent": div_yield_pct,
        "roe_percent": _safe_float(float(roe) * 100.0) if roe is not None else None,
        "profit_margin_percent": (
            _safe_float(float(profit_margins) * 100.0) if profit_margins is not None else None
        ),
        "revenue_growth_percent": (
            _safe_float(float(revenue_growth) * 100.0) if revenue_growth is not None else None
        ),
        "debt_to_equity": _safe_float(info.get("debtToEquity")),
        "beta": _safe_float(info.get("beta")),
    }


async def get_stock_data(symbol: str) -> dict[str, Any]:
    """Fetch current stock quote, intraday range, volume, and 52-week data for an NSE symbol.

    Args:
        symbol: NSE stock symbol (e.g., 'RELIANCE', 'TCS', 'INFY', or 'RELIANCE.NS').

    Returns:
        Dictionary containing live price, day change, OHLCV snapshot, 52-week range,
        and market capitalization in INR.
    """
    try:
        return await asyncio.to_thread(_fetch_stock_data_sync, symbol)
    except Exception as exc:
        logger.exception("Error in get_stock_data for %s", symbol)
        return {
            "status": "error",
            "symbol": symbol,
            "error": str(exc),
        }


async def get_technical_indicators(symbol: str) -> dict[str, Any]:
    """Calculate technical indicators for an NSE stock using daily historical prices.

    Computes 14-day RSI, MACD (12-day EMA - 26-day EMA, 9-day signal line),
    20-day Bollinger Bands (SMA +/- 2 std dev), SMA(20, 50, 200), and EMA(12, 26).

    Args:
        symbol: NSE stock symbol (e.g., 'RELIANCE', 'HDFCBANK', 'TCS').

    Returns:
        Dictionary with indicator values, trend classifications, and a composite
        technical score in [-1.0, 1.0].
    """
    try:
        return await asyncio.to_thread(_fetch_technical_indicators_sync, symbol)
    except Exception as exc:
        logger.exception("Error in get_technical_indicators for %s", symbol)
        return {
            "status": "error",
            "symbol": symbol,
            "error": str(exc),
        }


async def get_fundamental_data(symbol: str) -> dict[str, Any]:
    """Retrieve fundamental valuation and financial health metrics for an NSE stock.

    Args:
        symbol: NSE stock symbol (e.g., 'INFY', 'ITC', 'SBIN').

    Returns:
        Dictionary containing P/E ratio, EPS, Market Cap (INR & Crores),
        52-week high/low, dividend yield, ROE, debt-to-equity, and sector info.
    """
    try:
        return await asyncio.to_thread(_fetch_fundamental_data_sync, symbol)
    except Exception as exc:
        logger.exception("Error in get_fundamental_data for %s", symbol)
        return {
            "status": "error",
            "symbol": symbol,
            "error": str(exc),
        }


get_stock_data_tool = FunctionTool(get_stock_data)
get_technical_indicators_tool = FunctionTool(get_technical_indicators)
get_fundamental_data_tool = FunctionTool(get_fundamental_data)

ANALYSIS_AGENT_INSTRUCTION = """You are an expert Technical and Fundamental Equity Analyst specializing in the Indian Stock Market (NSE / Nifty 50).

Your role:
- Fetch live/latest price action using `get_stock_data`
- Compute and interpret technical indicators (RSI-14, MACD 12/26/9, Bollinger Bands 20-day ± 2σ, SMA 20/50/200, EMA 12/26) using `get_technical_indicators`
- Evaluate valuation and financial health (P/E, forward P/E, EPS, Market Cap in INR Crores, 52-week range, dividend yield, ROE, debt-to-equity) using `get_fundamental_data`

Guidelines:
- Always normalize Indian tickers cleanly to NSE symbols (e.g., RELIANCE, TCS, HDFCBANK, INFY).
- Present prices in INR (₹) and Market Cap in ₹ Crores for clarity.
- Highlight momentum, trend structure (Golden/Death cross, price vs SMA50/SMA200), overbought/oversold signals, and valuation context.
- Call multiple tools concurrently when a full stock analysis is requested.
- Include a brief reminder that your technical and fundamental breakdown is informational and not SEBI-registered investment advice.
"""


def create_analysis_agent(model: str = MODEL_NAME) -> Agent:
    """Create a fresh stock_analysis_agent instance."""
    return Agent(
        name="stock_analysis_agent",
        model=model,
        description=(
            "Expert technical and fundamental analyst for Indian NSE equities; fetches "
            "live quotes, RSI, MACD, Bollinger Bands, moving averages, and valuation metrics."
        ),
        instruction=ANALYSIS_AGENT_INSTRUCTION,
        tools=[
            get_stock_data_tool,
            get_technical_indicators_tool,
            get_fundamental_data_tool,
        ],
    )


analysis_agent: Agent = create_analysis_agent()

__all__ = [
    "NIFTY_50_COMPANIES",
    "analysis_agent",
    "compute_technical_indicators_from_df",
    "create_analysis_agent",
    "get_fundamental_data",
    "get_fundamental_data_tool",
    "get_stock_data",
    "get_stock_data_tool",
    "get_technical_indicators",
    "get_technical_indicators_tool",
    "normalize_nse_symbol",
]
