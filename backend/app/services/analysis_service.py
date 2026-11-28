"""Technical analysis and BigQuery ML feature-attribution service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import numpy as np
import pandas as pd
from google.cloud import bigquery

from .bigquery_service import BigQueryService, clean_symbol_identifier
from .cache_service import CacheService, cache_service
from .observability import get_logger, get_tracer

try:
    from .. import config as _app_config
except (ImportError, ValueError):
    try:
        from app import config as _app_config  # type: ignore[no-redef]
    except ImportError:
        _app_config = None

try:
    import yfinance as yf
except ImportError:  # pragma: no cover
    yf = None  # type: ignore[assignment]

logger = get_logger(__name__)


def _resolve_stock_name(symbol: str) -> str:
    """Resolve human-readable company name from config or symbol ticker."""
    if _app_config is not None:
        raw_symbols = getattr(_app_config, "NIFTY50_SYMBOLS", None)
        if isinstance(raw_symbols, dict) and symbol in raw_symbols:
            return str(raw_symbols[symbol])
        settings_obj = getattr(_app_config, "settings", None)
        if settings_obj is not None:
            s_symbols = getattr(settings_obj, "NIFTY50_SYMBOLS", None)
            if isinstance(s_symbols, dict) and symbol in s_symbols:
                return str(s_symbols[symbol])
    return symbol.split(".")[0]


def _to_clean_float(value: Any, decimals: int = 4) -> Optional[float]:
    """Convert scalar values to rounded Python float, turning NaN/inf into None."""
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(num):
        return None
    return round(num, decimals)


class AnalysisService:
    """Computes technical indicators using pure pandas/numpy and BigQuery ML TabNet-style attribution."""

    def __init__(
        self,
        bigquery_service: Optional[BigQueryService] = None,
        cache: Optional[CacheService] = None,
    ) -> None:
        """Initialize AnalysisService with optional BigQuery and cache dependencies."""
        self.bigquery_service = bigquery_service or BigQueryService()
        self.cache = cache or cache_service
        self._tracer = get_tracer(__name__)

    @staticmethod
    def _get_column(df: pd.DataFrame, name: str) -> pd.Series:
        """Extract a numeric column case-insensitively from an OHLCV DataFrame."""
        if df is None or df.empty:
            raise ValueError("Input DataFrame is empty.")
        lookup = {str(col).strip().lower().replace(" ", "_"): col for col in df.columns}
        key = name.strip().lower().replace(" ", "_")
        if key not in lookup:
            raise KeyError(f"Required column '{name}' not found in DataFrame columns: {list(df.columns)}")
        return pd.to_numeric(df[lookup[key]], errors="coerce").astype("float64")

    def calculate_rsi(self, df: pd.DataFrame, period: int = 14) -> pd.Series:
        """Calculate Wilder's Relative Strength Index (RSI).

        Args:
            df: DataFrame containing a ``close`` column.
            period: Lookback period (default 14).

        Returns:
            ``pd.Series`` of RSI values bounded in ``[0, 100]``.
        """
        if period <= 0:
            raise ValueError("RSI period must be positive.")

        close = self._get_column(df, "close")
        delta = close.diff()
        gains = delta.clip(lower=0.0)
        losses = (-delta).clip(lower=0.0)

        avg_gain = gains.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
        avg_loss = losses.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()

        rs = avg_gain / avg_loss.replace(0.0, np.nan)
        rsi = 100.0 - (100.0 / (1.0 + rs))

        # Handle edge cases where avg_loss == 0 cleanly
        both_zero = (avg_gain == 0.0) & (avg_loss == 0.0)
        pure_gain = (avg_gain > 0.0) & (avg_loss == 0.0)
        rsi = rsi.where(~both_zero, 50.0)
        rsi = rsi.where(~pure_gain, 100.0)
        rsi.name = f"rsi_{period}"
        return rsi

    def calculate_macd(
        self,
        df: pd.DataFrame,
        fast: int = 12,
        slow: int = 26,
        signal: int = 9,
    ) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Calculate MACD line, Signal line, and Histogram.

        Returns:
            Tuple ``(macd_line, signal_line, histogram)``.
        """
        if fast <= 0 or slow <= 0 or signal <= 0 or fast >= slow:
            raise ValueError("Invalid MACD periods; require 0 < fast < slow and signal > 0.")

        close = self._get_column(df, "close")
        ema_fast = close.ewm(span=fast, adjust=False).mean()
        ema_slow = close.ewm(span=slow, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=signal, adjust=False).mean()
        histogram = macd_line - signal_line

        macd_line.name = "macd"
        signal_line.name = "macd_signal"
        histogram.name = "macd_histogram"
        return macd_line, signal_line, histogram

    def calculate_bollinger_bands(
        self,
        df: pd.DataFrame,
        period: int = 20,
        std_dev: int = 2,
    ) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Calculate Bollinger Bands (Upper, Middle SMA, Lower).

        Uses population standard deviation (``ddof=0``) per standard Bollinger convention.
        """
        if period <= 1 or std_dev <= 0:
            raise ValueError("Bollinger Bands require period > 1 and std_dev > 0.")

        close = self._get_column(df, "close")
        middle = close.rolling(window=period, min_periods=period).mean()
        rolling_std = close.rolling(window=period, min_periods=period).std(ddof=0)
        upper = middle + (std_dev * rolling_std)
        lower = middle - (std_dev * rolling_std)

        upper.name = "bb_upper"
        middle.name = "bb_middle"
        lower.name = "bb_lower"
        return upper, middle, lower

    def calculate_sma(
        self,
        df: pd.DataFrame,
        periods: Optional[list[int]] = None,
    ) -> dict[int, pd.Series]:
        """Calculate Simple Moving Averages for each requested lookback period."""
        target_periods = periods if periods is not None else [20, 50, 200]
        close = self._get_column(df, "close")
        result: dict[int, pd.Series] = {}
        for period in target_periods:
            if period <= 0:
                raise ValueError(f"SMA period must be positive, got {period}")
            series = close.rolling(window=period, min_periods=period).mean()
            series.name = f"sma_{period}"
            result[period] = series
        return result

    def calculate_ema(
        self,
        df: pd.DataFrame,
        periods: Optional[list[int]] = None,
    ) -> dict[int, pd.Series]:
        """Calculate Exponential Moving Averages for each requested span period."""
        target_periods = periods if periods is not None else [12, 26, 50, 200]
        close = self._get_column(df, "close")
        result: dict[int, pd.Series] = {}
        for period in target_periods:
            if period <= 0:
                raise ValueError(f"EMA period must be positive, got {period}")
            series = close.ewm(span=period, adjust=False).mean()
            series.name = f"ema_{period}"
            result[period] = series
        return result

    def calculate_atr(self, df: pd.DataFrame, period: int = 14) -> pd.Series:
        """Calculate Wilder's Average True Range (ATR)."""
        if period <= 0:
            raise ValueError("ATR period must be positive.")

        high = self._get_column(df, "high")
        low = self._get_column(df, "low")
        close = self._get_column(df, "close")
        prev_close = close.shift(1)

        tr_components = pd.concat(
            [
                (high - low).abs(),
                (high - prev_close).abs(),
                (low - prev_close).abs(),
            ],
            axis=1,
        )
        true_range = tr_components.max(axis=1)
        atr = true_range.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
        atr.name = f"atr_{period}"
        return atr

    def calculate_stochastic(
        self,
        df: pd.DataFrame,
        k_period: int = 14,
        d_period: int = 3,
    ) -> tuple[pd.Series, pd.Series]:
        """Calculate Stochastic Oscillator (%K and smoothed %D)."""
        if k_period <= 0 or d_period <= 0:
            raise ValueError("Stochastic periods must be positive.")

        high = self._get_column(df, "high")
        low = self._get_column(df, "low")
        close = self._get_column(df, "close")

        lowest_low = low.rolling(window=k_period, min_periods=k_period).min()
        highest_high = high.rolling(window=k_period, min_periods=k_period).max()
        price_range = (highest_high - lowest_low).replace(0.0, np.nan)

        percent_k = 100.0 * (close - lowest_low) / price_range
        percent_k = percent_k.where(~((highest_high - lowest_low) == 0.0), 50.0)
        percent_d = percent_k.rolling(window=d_period, min_periods=d_period).mean()

        percent_k.name = "stoch_k"
        percent_d.name = "stoch_d"
        return percent_k, percent_d

    def calculate_vwap(self, df: pd.DataFrame) -> pd.Series:
        """Calculate Volume Weighted Average Price (VWAP).

        Resets per calendar day when intraday rows share dates; otherwise computes
        cumulative VWAP across the provided daily series.
        """
        high = self._get_column(df, "high")
        low = self._get_column(df, "low")
        close = self._get_column(df, "close")
        volume = self._get_column(df, "volume").clip(lower=0.0)

        typical_price = (high + low + close) / 3.0
        pv = typical_price * volume

        date_col = next(
            (col for col in df.columns if str(col).strip().lower() in ("date", "datetime", "timestamp")),
            None,
        )
        session_dates: Optional[pd.Series] = None
        if date_col is not None:
            session_dates = pd.to_datetime(df[date_col], errors="coerce").dt.date
        elif isinstance(df.index, pd.DatetimeIndex):
            session_dates = pd.Series(df.index.date, index=df.index)

        if session_dates is not None and session_dates.notna().all() and session_dates.nunique() < len(df):
            cum_pv = pv.groupby(session_dates).cumsum()
            cum_vol = volume.groupby(session_dates).cumsum().replace(0.0, np.nan)
            vwap = cum_pv / cum_vol
            vwap.name = "vwap"
            return vwap

        cum_vol = volume.cumsum().replace(0.0, np.nan)
        vwap = pv.cumsum() / cum_vol
        vwap.name = "vwap"
        return vwap

    def identify_support_resistance(
        self,
        df: pd.DataFrame,
        window: int = 5,
        num_levels: int = 3,
        cluster_tolerance: float = 0.015,
    ) -> dict[str, Any]:
        """Identify support/resistance zones using swing pivots and classic session pivot points."""
        high = self._get_column(df, "high")
        low = self._get_column(df, "low")
        close = self._get_column(df, "close")

        current_price = float(close.dropna().iloc[-1])
        last_high = float(high.dropna().iloc[-1])
        last_low = float(low.dropna().iloc[-1])

        pivot_point = (last_high + last_low + current_price) / 3.0
        pivot_levels = {
            "pivot": round(pivot_point, 2),
            "r1": round((2.0 * pivot_point) - last_low, 2),
            "s1": round((2.0 * pivot_point) - last_high, 2),
            "r2": round(pivot_point + (last_high - last_low), 2),
            "s2": round(pivot_point - (last_high - last_low), 2),
            "r3": round(last_high + 2.0 * (pivot_point - last_low), 2),
            "s3": round(last_low - 2.0 * (last_high - pivot_point), 2),
        }

        span = (2 * max(1, window)) + 1
        rolling_max = high.rolling(window=span, center=True).max()
        rolling_min = low.rolling(window=span, center=True).min()

        swing_highs = high[high == rolling_max].dropna().tolist()
        swing_lows = low[low == rolling_min].dropna().tolist()

        def _cluster_levels(raw_levels: list[float]) -> list[tuple[float, int]]:
            if not raw_levels:
                return []
            sorted_vals = sorted(raw_levels)
            clusters: list[list[float]] = [[sorted_vals[0]]]
            for val in sorted_vals[1:]:
                cluster_mean = sum(clusters[-1]) / len(clusters[-1])
                if cluster_mean > 0 and abs(val - cluster_mean) / cluster_mean <= cluster_tolerance:
                    clusters[-1].append(val)
                else:
                    clusters.append([val])
            return [(round(sum(c) / len(c), 2), len(c)) for c in clusters]

        clustered_supports = [
            {"level": lvl, "strength": cnt}
            for lvl, cnt in _cluster_levels(swing_lows)
            if lvl < current_price
        ]
        clustered_resistances = [
            {"level": lvl, "strength": cnt}
            for lvl, cnt in _cluster_levels(swing_highs)
            if lvl > current_price
        ]

        # Sort closest to current price first while preserving strength metadata
        clustered_supports.sort(key=lambda item: item["level"], reverse=True)
        clustered_resistances.sort(key=lambda item: item["level"])

        supports = [item["level"] for item in clustered_supports[:num_levels]]
        resistances = [item["level"] for item in clustered_resistances[:num_levels]]

        # Fall back to session pivot levels if swing window yields too few levels
        if not supports:
            supports = sorted(
                [lvl for lvl in (pivot_levels["s1"], pivot_levels["s2"], pivot_levels["s3"]) if lvl < current_price],
                reverse=True,
            )[:num_levels]
        if not resistances:
            resistances = sorted(
                [lvl for lvl in (pivot_levels["r1"], pivot_levels["r2"], pivot_levels["r3"]) if lvl > current_price]
            )[:num_levels]

        return {
            "current_price": round(current_price, 2),
            "support_levels": supports,
            "resistance_levels": resistances,
            "nearest_support": supports[0] if supports else None,
            "nearest_resistance": resistances[0] if resistances else None,
            "support_zones": clustered_supports[:num_levels],
            "resistance_zones": clustered_resistances[:num_levels],
            "pivot_points": pivot_levels,
        }

    def _load_symbol_dataframe_sync(self, symbol: str, days: int = 365) -> pd.DataFrame:
        """Load recent OHLCV data for ``symbol`` from BigQuery with yfinance fallback."""
        try:
            table_id = self.bigquery_service._table_ref("stock_prices")
            sql = f"""
            SELECT date, open, high, low, close, adj_close, volume
            FROM `{table_id}`
            WHERE symbol = @symbol
              AND date >= DATE_SUB(CURRENT_DATE(), INTERVAL @days DAY)
            ORDER BY date ASC
            """
            params = [
                bigquery.ScalarQueryParameter("symbol", "STRING", symbol),
                bigquery.ScalarQueryParameter("days", "INT64", int(days)),
            ]
            rows = self.bigquery_service.execute_query_sync(
                sql, params=params, operation="load_analysis_prices"
            )
            if rows:
                return pd.DataFrame(rows)
        except Exception as exc:
            logger.warning(
                "BigQuery price lookup failed for %s, attempting yfinance fallback: %s",
                symbol,
                exc,
            )

        if yf is not None:
            hist = yf.Ticker(symbol).history(period="1y", auto_adjust=False)
            if hist is not None and not hist.empty:
                hist = hist.reset_index()
                hist.columns = [str(c).strip().lower().replace(" ", "_") for c in hist.columns]
                return hist

        raise ValueError(f"No historical price data available for {symbol}")

    def get_full_analysis(
        self,
        symbol: str,
        df: Optional[pd.DataFrame] = None,
    ) -> dict[str, Any]:
        """Compute a complete technical analysis report for ``symbol``."""
        cache_key = f"analysis:full:{symbol.upper()}"
        if df is None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        with self._tracer.start_as_current_span("analysis.get_full_analysis") as span:
            span.set_attribute("stock.symbol", symbol)
            work = df.copy() if df is not None else self._load_symbol_dataframe_sync(symbol)
            if work.empty:
                raise ValueError(f"Insufficient price history to analyze {symbol}")

            close = self._get_column(work, "close")
            rsi_series = self.calculate_rsi(work, period=14)
            macd_line, macd_signal, macd_hist = self.calculate_macd(work)
            bb_upper, bb_middle, bb_lower = self.calculate_bollinger_bands(work)
            sma_map = self.calculate_sma(work, [20, 50, 200])
            ema_map = self.calculate_ema(work, [9, 12, 26, 50, 200])
            atr_series = self.calculate_atr(work, period=14)
            stoch_k, stoch_d = self.calculate_stochastic(work)
            vwap_series = self.calculate_vwap(work)
            support_resistance = self.identify_support_resistance(work)

            latest_close = _to_clean_float(close.iloc[-1])
            latest_rsi = _to_clean_float(rsi_series.iloc[-1], 2)
            latest_macd = _to_clean_float(macd_line.iloc[-1], 4)
            latest_macd_sig = _to_clean_float(macd_signal.iloc[-1], 4)
            latest_macd_hist = _to_clean_float(macd_hist.iloc[-1], 4)
            latest_bb_upper = _to_clean_float(bb_upper.iloc[-1], 2)
            latest_bb_mid = _to_clean_float(bb_middle.iloc[-1], 2)
            latest_bb_lower = _to_clean_float(bb_lower.iloc[-1], 2)
            latest_atr = _to_clean_float(atr_series.iloc[-1], 4)
            latest_stoch_k = _to_clean_float(stoch_k.iloc[-1], 2)
            latest_stoch_d = _to_clean_float(stoch_d.iloc[-1], 2)
            latest_vwap = _to_clean_float(vwap_series.iloc[-1], 2)

            sma_values = {f"sma_{p}": _to_clean_float(s.iloc[-1], 2) for p, s in sma_map.items()}
            ema_values = {f"ema_{p}": _to_clean_float(s.iloc[-1], 2) for p, s in ema_map.items()}

            # Generate structured technical signals
            signals: dict[str, str] = {}
            bullish_points = 0
            bearish_points = 0

            if latest_rsi is not None:
                if latest_rsi >= 70:
                    signals["rsi"] = "overbought"
                    bearish_points += 1
                elif latest_rsi <= 30:
                    signals["rsi"] = "oversold"
                    bullish_points += 1
                elif latest_rsi >= 55:
                    signals["rsi"] = "bullish_momentum"
                    bullish_points += 1
                elif latest_rsi <= 45:
                    signals["rsi"] = "bearish_momentum"
                    bearish_points += 1
                else:
                    signals["rsi"] = "neutral"

            if latest_macd is not None and latest_macd_sig is not None:
                if latest_macd > latest_macd_sig:
                    signals["macd"] = "bullish"
                    bullish_points += 1
                elif latest_macd < latest_macd_sig:
                    signals["macd"] = "bearish"
                    bearish_points += 1
                else:
                    signals["macd"] = "neutral"

            sma_50 = sma_values.get("sma_50")
            sma_200 = sma_values.get("sma_200")
            if sma_50 is not None and sma_200 is not None:
                if sma_50 > sma_200:
                    signals["trend_cross"] = "golden_cross"
                    bullish_points += 1
                else:
                    signals["trend_cross"] = "death_cross"
                    bearish_points += 1

            if latest_close is not None and latest_bb_upper is not None and latest_bb_lower is not None:
                if latest_close >= latest_bb_upper:
                    signals["bollinger"] = "upper_band_breakout"
                elif latest_close <= latest_bb_lower:
                    signals["bollinger"] = "lower_band_touch"
                else:
                    signals["bollinger"] = "within_bands"

            if latest_stoch_k is not None and latest_stoch_d is not None:
                if latest_stoch_k >= 80:
                    signals["stochastic"] = "overbought"
                    bearish_points += 1
                elif latest_stoch_k <= 20:
                    signals["stochastic"] = "oversold"
                    bullish_points += 1
                elif latest_stoch_k > latest_stoch_d:
                    signals["stochastic"] = "bullish"
                    bullish_points += 1
                else:
                    signals["stochastic"] = "bearish"
                    bearish_points += 1

            net_score = bullish_points - bearish_points
            overall_bias = "BULLISH" if net_score > 0 else ("BEARISH" if net_score < 0 else "NEUTRAL")

            analysis = {
                "symbol": symbol,
                "as_of": datetime.now(timezone.utc).isoformat(),
                "observations": len(work),
                "current_price": latest_close,
                "indicators": {
                    "rsi_14": latest_rsi,
                    "macd": {
                        "macd_line": latest_macd,
                        "signal_line": latest_macd_sig,
                        "histogram": latest_macd_hist,
                    },
                    "bollinger_bands": {
                        "upper": latest_bb_upper,
                        "middle": latest_bb_mid,
                        "lower": latest_bb_lower,
                        "bandwidth_pct": (
                            round(((latest_bb_upper - latest_bb_lower) / latest_bb_mid) * 100.0, 2)
                            if latest_bb_upper is not None
                            and latest_bb_lower is not None
                            and latest_bb_mid not in (None, 0.0)
                            else None
                        ),
                    },
                    "sma": sma_values,
                    "ema": ema_values,
                    "atr_14": latest_atr,
                    "stochastic": {
                        "k": latest_stoch_k,
                        "d": latest_stoch_d,
                    },
                    "vwap": latest_vwap,
                },
                "support_resistance": support_resistance,
                "signals": signals,
                "overall_bias": overall_bias,
                "signal_score": net_score,
            }

            if df is None:
                self.cache.set(cache_key, analysis, ttl=300)
            return analysis

    def analyze_stock(
        self,
        symbol: str,
        df: Optional[pd.DataFrame] = None,
    ) -> dict[str, Any]:
        """Compute technical analysis formatted for ``AnalysisResult`` API responses."""
        full = self.get_full_analysis(symbol, df=df)
        indicators = full["indicators"]
        signals = full["signals"]
        sr = full["support_resistance"]
        current_price = full.get("current_price")

        def _map_directional(raw_sig: Optional[str]) -> str:
            if raw_sig in ("bullish", "oversold", "bullish_momentum", "golden_cross", "lower_band_touch"):
                return "bullish"
            if raw_sig in ("bearish", "overbought", "bearish_momentum", "death_cross"):
                return "bearish"
            return "neutral"

        tech_list: list[dict[str, Any]] = []
        if indicators.get("rsi_14") is not None:
            tech_list.append(
                {
                    "name": "RSI (14)",
                    "value": indicators["rsi_14"],
                    "signal": _map_directional(signals.get("rsi")),
                }
            )
        macd_val = indicators.get("macd", {}).get("macd_line")
        if macd_val is not None:
            tech_list.append(
                {
                    "name": "MACD (12,26,9)",
                    "value": macd_val,
                    "signal": _map_directional(signals.get("macd")),
                }
            )
        sma_map = indicators.get("sma", {})
        if sma_map.get("sma_50") is not None:
            sma50 = sma_map["sma_50"]
            sma_sig = (
                "bullish"
                if current_price is not None and current_price > sma50
                else ("bearish" if current_price is not None and current_price < sma50 else "neutral")
            )
            tech_list.append({"name": "SMA (50)", "value": sma50, "signal": sma_sig})
        if sma_map.get("sma_200") is not None:
            tech_list.append(
                {
                    "name": "SMA (200)",
                    "value": sma_map["sma_200"],
                    "signal": _map_directional(signals.get("trend_cross")),
                }
            )
        bb = indicators.get("bollinger_bands", {})
        if bb.get("middle") is not None:
            bb_sig = (
                "bullish"
                if current_price is not None and current_price >= bb["middle"]
                else ("bearish" if current_price is not None else "neutral")
            )
            tech_list.append({"name": "Bollinger Middle (20)", "value": bb["middle"], "signal": bb_sig})
        if indicators.get("atr_14") is not None:
            tech_list.append({"name": "ATR (14)", "value": indicators["atr_14"], "signal": "neutral"})
        stoch_k = indicators.get("stochastic", {}).get("k")
        if stoch_k is not None:
            tech_list.append(
                {
                    "name": "Stochastic %K (14,3)",
                    "value": stoch_k,
                    "signal": _map_directional(signals.get("stochastic")),
                }
            )
        vwap_val = indicators.get("vwap")
        if vwap_val is not None:
            vwap_sig = (
                "bullish"
                if current_price is not None and current_price > vwap_val
                else ("bearish" if current_price is not None and current_price < vwap_val else "neutral")
            )
            tech_list.append({"name": "VWAP", "value": vwap_val, "signal": vwap_sig})

        bias = full.get("overall_bias", "NEUTRAL")
        rsi_txt = indicators.get("rsi_14")
        macd_txt = signals.get("macd", "neutral")
        summary = (
            f"{symbol} shows an overall {bias.lower()} technical posture "
            f"(score={full.get('signal_score', 0)}, RSI={rsi_txt}, MACD={macd_txt})."
        )

        return {
            "symbol": symbol,
            "name": _resolve_stock_name(symbol),
            "technical_indicators": tech_list,
            "support_levels": sr.get("support_levels", []),
            "resistance_levels": sr.get("resistance_levels", []),
            "trend": bias.lower(),
            "summary": summary,
        }

    def get_tabfm_analysis(self, symbol: str) -> dict[str, Any]:
        """Train a BigQuery ML boosted-tree regressor with global explainability and extract feature importances."""
        cache_key = f"analysis:tabfm:{symbol.upper()}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        project = self.bigquery_service._require_project_id()
        dataset = self.bigquery_service.dataset_id
        symbol_clean = clean_symbol_identifier(symbol)
        model_id = f"{project}.{dataset}.tabfm_{symbol_clean}"
        prices_table = f"{project}.{dataset}.stock_prices"

        create_model_sql = f"""
        CREATE OR REPLACE MODEL `{model_id}`
        OPTIONS(
          MODEL_TYPE='BOOSTED_TREE_REGRESSOR',
          INPUT_LABEL_COLS=['next_day_return'],
          ENABLE_GLOBAL_EXPLAIN=TRUE
        ) AS
        WITH base AS (
          SELECT
            date,
            open,
            high,
            low,
            close,
            volume,
            LAG(close, 1) OVER (ORDER BY date) AS prev_close_1,
            LAG(close, 5) OVER (ORDER BY date) AS prev_close_5,
            LAG(close, 20) OVER (ORDER BY date) AS prev_close_20,
            AVG(close) OVER (ORDER BY date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS sma_5,
            AVG(close) OVER (ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS sma_20,
            AVG(close) OVER (ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma_50,
            STDDEV(close) OVER (ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS volatility_20,
            AVG(volume) OVER (ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS avg_volume_20,
            LEAD(close, 1) OVER (ORDER BY date) AS next_close
          FROM `{prices_table}`
          WHERE symbol = @symbol
        ),
        features AS (
          SELECT
            SAFE_DIVIDE(close - prev_close_1, prev_close_1) AS return_1d,
            SAFE_DIVIDE(close - prev_close_5, prev_close_5) AS return_5d,
            SAFE_DIVIDE(close - prev_close_20, prev_close_20) AS return_20d,
            SAFE_DIVIDE(high - low, close) AS intraday_range_pct,
            SAFE_DIVIDE(close - open, open) AS open_close_pct,
            SAFE_DIVIDE(close - sma_5, sma_5) AS dist_sma_5,
            SAFE_DIVIDE(close - sma_20, sma_20) AS dist_sma_20,
            SAFE_DIVIDE(close - sma_50, sma_50) AS dist_sma_50,
            SAFE_DIVIDE(volatility_20, close) AS norm_volatility_20,
            SAFE_DIVIDE(volume, avg_volume_20) AS volume_ratio_20,
            SAFE_DIVIDE(next_close - close, close) AS next_day_return
          FROM base
          WHERE prev_close_20 IS NOT NULL
            AND next_close IS NOT NULL
            AND close > 0
        )
        SELECT *
        FROM features
        WHERE next_day_return IS NOT NULL
        """

        explain_sql = f"""
        SELECT feature, attribution
        FROM ML.GLOBAL_EXPLAIN(MODEL `{model_id}`)
        ORDER BY attribution DESC
        """

        evaluate_sql = f"""
        SELECT *
        FROM ML.EVALUATE(MODEL `{model_id}`)
        """

        params = [bigquery.ScalarQueryParameter("symbol", "STRING", symbol)]

        with self._tracer.start_as_current_span("analysis.get_tabfm_analysis") as span:
            span.set_attribute("stock.symbol", symbol)
            span.set_attribute("bqml.model_id", model_id)
            self.bigquery_service.execute_query_sync(
                create_model_sql, params=params, operation="create_tabfm_model"
            )
            explain_rows = self.bigquery_service.execute_query_sync(
                explain_sql, operation="tabfm_global_explain"
            )
            eval_rows = self.bigquery_service.execute_query_sync(
                evaluate_sql, operation="tabfm_evaluate"
            )

            total_attr = sum(abs(float(r.get("attribution") or 0.0)) for r in explain_rows)
            feature_importances = []
            for row in explain_rows:
                raw_attr = float(row.get("attribution") or 0.0)
                norm = (abs(raw_attr) / total_attr) if total_attr > 0 else 0.0
                feature_importances.append(
                    {
                        "feature": str(row.get("feature")),
                        "attribution": round(raw_attr, 6),
                        "importance_pct": round(norm * 100.0, 2),
                    }
                )

            evaluation = (
                {k: _to_clean_float(v, 6) for k, v in eval_rows[0].items()}
                if eval_rows
                else {}
            )

            result = {
                "symbol": symbol,
                "model_id": model_id,
                "model_type": "BOOSTED_TREE_REGRESSOR",
                "target": "next_day_return",
                "feature_importances": feature_importances,
                "top_drivers": [item["feature"] for item in feature_importances[:3]],
                "evaluation": evaluation,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
            self.cache.set(cache_key, result, ttl=3600)
            return result
