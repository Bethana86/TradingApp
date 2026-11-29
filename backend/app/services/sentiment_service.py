"""Market and stock news sentiment service backed by Google News RSS and Vertex AI Gemini."""

from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Optional
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from .cache_service import CacheService, cache_service
from .observability import get_logger, get_metrics, get_tracer

try:
    from .. import config as _app_config
except (ImportError, ValueError):
    try:
        from app import config as _app_config  # type: ignore[no-redef]
    except ImportError:
        _app_config = None

# Module-level symbol hook so tests can patch cleanly without slow upfront proto import.
GenerativeModel: Any = None

logger = get_logger(__name__)

DEFAULT_COMPANY_NAMES: dict[str, str] = {
    "ADANIENT.NS": "Adani Enterprises",
    "ADANIPORTS.NS": "Adani Ports",
    "APOLLOHOSP.NS": "Apollo Hospitals",
    "ASIANPAINT.NS": "Asian Paints",
    "AXISBANK.NS": "Axis Bank",
    "BAJAJ-AUTO.NS": "Bajaj Auto",
    "BAJFINANCE.NS": "Bajaj Finance",
    "BAJAJFINSV.NS": "Bajaj Finserv",
    "BEL.NS": "Bharat Electronics",
    "BHARTIARTL.NS": "Bharti Airtel",
    "BPCL.NS": "Bharat Petroleum",
    "BRITANNIA.NS": "Britannia Industries",
    "CIPLA.NS": "Cipla",
    "COALINDIA.NS": "Coal India",
    "DRREDDY.NS": "Dr Reddy's Laboratories",
    "EICHERMOT.NS": "Eicher Motors",
    "GRASIM.NS": "Grasim Industries",
    "HCLTECH.NS": "HCL Technologies",
    "HDFCBANK.NS": "HDFC Bank",
    "HDFCLIFE.NS": "HDFC Life Insurance",
    "HEROMOTOCO.NS": "Hero MotoCorp",
    "HINDALCO.NS": "Hindalco Industries",
    "HINDUNILVR.NS": "Hindustan Unilever",
    "ICICIBANK.NS": "ICICI Bank",
    "INDUSINDBK.NS": "IndusInd Bank",
    "INFY.NS": "Infosys",
    "ITC.NS": "ITC Limited",
    "JSWSTEEL.NS": "JSW Steel",
    "KOTAKBANK.NS": "Kotak Mahindra Bank",
    "LT.NS": "Larsen & Toubro",
    "M&M.NS": "Mahindra & Mahindra",
    "MARUTI.NS": "Maruti Suzuki",
    "NESTLEIND.NS": "Nestle India",
    "NTPC.NS": "NTPC",
    "ONGC.NS": "ONGC",
    "POWERGRID.NS": "Power Grid Corporation",
    "RELIANCE.NS": "Reliance Industries",
    "SBILIFE.NS": "SBI Life Insurance",
    "SBIN.NS": "State Bank of India",
    "SHRIRAMFIN.NS": "Shriram Finance",
    "SUNPHARMA.NS": "Sun Pharmaceutical",
    "TATACONSUM.NS": "Tata Consumer Products",
    "TATAMOTORS.NS": "Tata Motors",
    "TATASTEEL.NS": "Tata Steel",
    "TCS.NS": "Tata Consultancy Services",
    "TECHM.NS": "Tech Mahindra",
    "TITAN.NS": "Titan Company",
    "TRENT.NS": "Trent",
    "ULTRACEMCO.NS": "UltraTech Cement",
    "WIPRO.NS": "Wipro",
}

_POSITIVE_LEXICON = frozenset(
    {
        "surge",
        "surges",
        "rally",
        "rallies",
        "gain",
        "gains",
        "profit",
        "profits",
        "beat",
        "beats",
        "outperform",
        "upgrade",
        "upgraded",
        "bullish",
        "growth",
        "record",
        "strong",
        "expansion",
        "dividend",
        "buy",
        "soar",
        "soars",
        "jump",
        "jumps",
        "recovery",
    }
)
_NEGATIVE_LEXICON = frozenset(
    {
        "fall",
        "falls",
        "drop",
        "drops",
        "plunge",
        "plunges",
        "loss",
        "losses",
        "miss",
        "misses",
        "downgrade",
        "downgraded",
        "bearish",
        "decline",
        "declines",
        "weak",
        "slump",
        "slumps",
        "sell",
        "selloff",
        "probe",
        "penalty",
        "fraud",
        "crash",
        "risk",
    }
)


def _resolve_setting(*names: str, default: Optional[str] = None) -> Optional[str]:
    if _app_config is not None:
        settings_obj = getattr(_app_config, "settings", None)
        for name in names:
            if settings_obj is not None:
                val = getattr(settings_obj, name, None)
                if val:
                    return str(val)
            val = getattr(_app_config, name, None)
            if val:
                return str(val)
    for name in names:
        env_val = os.getenv(name)
        if env_val:
            return env_val
    return default


def _resolve_company_name(symbol: str, company_name: Optional[str] = None) -> str:
    if company_name and company_name.strip():
        return company_name.strip()
    if _app_config is not None:
        raw_symbols = getattr(_app_config, "NIFTY50_SYMBOLS", None)
        if isinstance(raw_symbols, dict) and symbol in raw_symbols:
            return str(raw_symbols[symbol])
        name_map = getattr(_app_config, "COMPANY_NAMES", None)
        if isinstance(name_map, dict) and symbol in name_map:
            return str(name_map[symbol])
    if symbol.upper() in DEFAULT_COMPANY_NAMES:
        return DEFAULT_COMPANY_NAMES[symbol.upper()]
    return symbol.split(".")[0]


def _classify_score(score: float) -> str:
    if score >= 0.15:
        return "positive"
    if score <= -0.15:
        return "negative"
    return "neutral"


def _parse_pub_date(raw_date: Optional[str]) -> str:
    if not raw_date:
        return datetime.now(timezone.utc).isoformat()
    try:
        dt = parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return datetime.now(timezone.utc).isoformat()


class SentimentService:
    """Fetches Indian financial news via Google News RSS and scores sentiment with Vertex AI Gemini."""

    GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search"

    def __init__(
        self,
        project_id: Optional[str] = None,
        location: Optional[str] = None,
        model_name: Optional[str] = None,
        cache: Optional[CacheService] = None,
        cache_ttl: int = 900,
        max_news_items: int = 12,
        max_concurrency: int = 5,
    ) -> None:
        """Initialize SentimentService with Vertex AI Gemini and TTL caching."""
        self.project_id = project_id or _resolve_setting(
            "GCP_PROJECT_ID", "gcp_project_id", "GOOGLE_CLOUD_PROJECT", "PROJECT_ID"
        )
        self.location = (
            location
            or _resolve_setting(
                "VERTEX_LOCATION", "vertex_location", "GCP_LOCATION", default="asia-south1"
            )
            or "asia-south1"
        )
        self.model_name = (
            model_name
            or _resolve_setting("GEMINI_MODEL", "gemini_model", default="gemini-2.5-flash")
            or "gemini-2.5-flash"
        )
        self.cache = cache or cache_service
        self.cache_ttl = max(1, int(cache_ttl))
        self.max_news_items = max(1, int(max_news_items))
        self.max_concurrency = max(1, int(max_concurrency))
        self._vertex_initialized = False
        self._model: Any = None
        self._tracer = get_tracer(__name__)

    def _get_gemini_model(self) -> Any:
        """Lazily initialize Vertex AI and return a ``GenerativeModel`` instance."""
        global GenerativeModel
        if self._model is not None:
            return self._model

        if GenerativeModel is None:
            import vertexai
            from vertexai.generative_models import GenerativeModel as VertexGenerativeModel

            GenerativeModel = VertexGenerativeModel
            if not self._vertex_initialized:
                vertexai.init(project=self.project_id, location=self.location)
                self._vertex_initialized = True
        elif not self._vertex_initialized:
            try:
                import vertexai

                vertexai.init(project=self.project_id, location=self.location)
            except Exception:
                pass
            self._vertex_initialized = True

        self._model = GenerativeModel(self.model_name)
        return self._model

    async def _fetch_rss_items(self, query: str, limit: Optional[int] = None) -> list[dict[str, Any]]:
        """Query Google News RSS for ``query`` and parse XML items with BeautifulSoup."""
        max_items = limit or self.max_news_items
        encoded_query = quote_plus(query)
        url = f"{self.GOOGLE_NEWS_RSS_URL}?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"

        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; IndianTradingApp/1.0; +https://news.google.com)"
        }
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            xml_text = response.text

        try:
            soup = BeautifulSoup(xml_text, "xml")
        except Exception:
            soup = BeautifulSoup(xml_text, "html.parser")

        articles: list[dict[str, Any]] = []
        seen_titles: set[str] = set()

        for item in soup.find_all("item"):
            title_tag = item.find("title")
            if not title_tag:
                continue
            title = title_tag.get_text(strip=True)
            norm_title = title.lower()
            if not title or norm_title in seen_titles:
                continue
            seen_titles.add(norm_title)

            link_tag = item.find("link")
            source_tag = item.find("source")
            pub_date_tag = item.find("pubDate") or item.find("pubdate")
            desc_tag = item.find("description")

            summary_text = ""
            if desc_tag and desc_tag.get_text():
                desc_soup = BeautifulSoup(desc_tag.get_text(), "html.parser")
                summary_text = desc_soup.get_text(" ", strip=True)

            articles.append(
                {
                    "title": title,
                    "link": link_tag.get_text(strip=True) if link_tag else "",
                    "source": source_tag.get_text(strip=True) if source_tag else "Google News",
                    "published_at": _parse_pub_date(
                        pub_date_tag.get_text(strip=True) if pub_date_tag else None
                    ),
                    "summary": summary_text,
                }
            )
            if len(articles) >= max_items:
                break

        return articles

    async def fetch_news(self, symbol: str, company_name: str = "") -> list[dict[str, Any]]:
        """Fetch recent Indian stock market news headlines for ``symbol`` from Google News RSS."""
        resolved_name = _resolve_company_name(symbol, company_name)
        base_ticker = symbol.split(".")[0]
        query = (
            f'"{resolved_name}" OR "{base_ticker}" NSE stock'
            if resolved_name.lower() != base_ticker.lower()
            else f'"{base_ticker}" NSE stock India'
        )
        with self._tracer.start_as_current_span("sentiment.fetch_news") as span:
            span.set_attribute("stock.symbol", symbol)
            span.set_attribute("stock.company_name", resolved_name)
            try:
                articles = await self._fetch_rss_items(query)
                span.set_attribute("news.count", len(articles))
                return articles
            except Exception as exc:
                span.record_exception(exc)
                logger.error("Failed fetching Google News RSS for %s: %s", symbol, exc)
                return []

    @staticmethod
    def _parse_gemini_json(raw_text: str) -> dict[str, Any]:
        """Extract JSON sentiment fields from Gemini output, handling code fences."""
        cleaned = raw_text.strip()
        fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
        if fence_match:
            cleaned = fence_match.group(1)
        else:
            brace_match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
            if brace_match:
                cleaned = brace_match.group(0)

        parsed = json.loads(cleaned)
        raw_score = float(parsed.get("score", 0.0))
        score = max(-1.0, min(1.0, raw_score))
        raw_label = str(parsed.get("label", "")).strip().lower()
        label = raw_label if raw_label in ("positive", "negative", "neutral") else _classify_score(score)
        confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.75))))
        reasoning = str(parsed.get("reasoning", "")).strip()
        return {
            "label": label,
            "score": round(score, 4),
            "confidence": round(confidence, 4),
            "reasoning": reasoning,
        }

    @staticmethod
    def _fallback_lexical_sentiment(text: str) -> dict[str, Any]:
        """Fallback financial lexicon scorer when Vertex AI Gemini is unreachable."""
        tokens = re.findall(r"[a-zA-Z]+", text.lower())
        pos_hits = sum(1 for tok in tokens if tok in _POSITIVE_LEXICON)
        neg_hits = sum(1 for tok in tokens if tok in _NEGATIVE_LEXICON)
        total = pos_hits + neg_hits
        if total == 0:
            return {
                "label": "neutral",
                "score": 0.0,
                "confidence": 0.4,
                "reasoning": "Lexical fallback detected neutral financial wording.",
                "provider": "lexical_fallback",
            }
        score = max(-1.0, min(1.0, (pos_hits - neg_hits) / max(2, total)))
        return {
            "label": _classify_score(score),
            "score": round(score, 4),
            "confidence": 0.55,
            "reasoning": f"Lexical fallback matched {pos_hits} positive and {neg_hits} negative terms.",
            "provider": "lexical_fallback",
        }

    async def analyze_text_sentiment(self, text: str) -> dict[str, Any]:
        """Score sentiment of financial text using Vertex AI Gemini on a ``[-1.0, 1.0]`` scale."""
        if not text or not text.strip():
            return {
                "label": "neutral",
                "score": 0.0,
                "confidence": 0.0,
                "reasoning": "Empty text provided.",
                "provider": "none",
            }

        prompt = (
            "You are an Indian equity market sentiment analyst. Analyze the following financial news "
            "headline/text and respond strictly with JSON containing keys:\n"
            '- "label": one of "positive", "negative", or "neutral"\n'
            '- "score": float from -1.0 (very bearish/negative) to 1.0 (very bullish/positive)\n'
            '- "confidence": float from 0.0 to 1.0\n'
            '- "reasoning": concise one-sentence justification\n\n'
            f"Text: {text.strip()}"
        )

        with self._tracer.start_as_current_span("sentiment.analyze_text_sentiment") as span:
            try:
                model = self._get_gemini_model()
                response = await asyncio.to_thread(model.generate_content, prompt)
                response_text = getattr(response, "text", None)
                if not response_text and getattr(response, "candidates", None):
                    response_text = response.candidates[0].content.parts[0].text
                parsed = self._parse_gemini_json(str(response_text))
                parsed["provider"] = "vertex_ai_gemini"
                try:
                    get_metrics().sentiment_analyses.add(1, {"provider": "vertex_ai_gemini"})
                except Exception:
                    pass
                return parsed
            except Exception as exc:
                span.record_exception(exc)
                logger.warning(
                    "Vertex AI Gemini sentiment analysis failed, using lexical fallback: %s",
                    exc,
                )
                return self._fallback_lexical_sentiment(text)

    async def _score_articles(self, articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Score a batch of news articles concurrently bounded by semaphore."""
        semaphore = asyncio.Semaphore(self.max_concurrency)

        async def _analyze_item(article: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                combined_text = article["title"]
                if article.get("summary"):
                    combined_text = f"{article['title']}. {article['summary']}"
                sentiment = await self.analyze_text_sentiment(combined_text)
                return {**article, **sentiment}

        return list(await asyncio.gather(*(_analyze_item(item) for item in articles)))

    async def get_stock_sentiment(
        self,
        symbol: str,
        company_name: Optional[str] = None,
    ) -> dict[str, Any]:
        """Compute aggregated news sentiment for a stock symbol with TTL caching."""
        cache_key = f"sentiment:stock:{symbol.upper()}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            try:
                get_metrics().cache_operations.add(1, {"namespace": "sentiment", "outcome": "hit"})
            except Exception:
                pass
            return cached

        resolved_name = _resolve_company_name(symbol, company_name)
        with self._tracer.start_as_current_span("sentiment.get_stock_sentiment") as span:
            span.set_attribute("stock.symbol", symbol)
            articles = await self.fetch_news(symbol, resolved_name)
            if not articles:
                result = {
                    "symbol": symbol,
                    "company_name": resolved_name,
                    "overall_label": "neutral",
                    "overall_score": 0.0,
                    "article_count": 0,
                    "breakdown": {"positive": 0, "negative": 0, "neutral": 0},
                    "articles": [],
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                }
                self.cache.set(cache_key, result, ttl=self.cache_ttl)
                return result

            scored = await self._score_articles(articles)
            total_weight = sum(max(0.1, item.get("confidence", 0.5)) for item in scored)
            weighted_score = (
                sum(item["score"] * max(0.1, item.get("confidence", 0.5)) for item in scored)
                / total_weight
                if total_weight > 0
                else 0.0
            )
            overall_score = round(max(-1.0, min(1.0, weighted_score)), 4)

            breakdown = {
                "positive": sum(1 for item in scored if item["label"] == "positive"),
                "negative": sum(1 for item in scored if item["label"] == "negative"),
                "neutral": sum(1 for item in scored if item["label"] == "neutral"),
            }

            result = {
                "symbol": symbol,
                "company_name": resolved_name,
                "overall_label": _classify_score(overall_score),
                "overall_score": overall_score,
                "article_count": len(scored),
                "breakdown": breakdown,
                "articles": scored,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
            self.cache.set(cache_key, result, ttl=self.cache_ttl)
            return result

    async def analyze_sentiment(
        self,
        symbol: str,
        company_name: Optional[str] = None,
    ) -> dict[str, Any]:
        """Compute stock sentiment formatted for ``SentimentResult`` API responses."""
        stock_sent = await self.get_stock_sentiment(symbol, company_name=company_name)
        items = [
            {
                "source": item.get("source") or "Google News",
                "headline": item.get("title") or "",
                "sentiment": item.get("label") or "neutral",
                "score": item.get("score", 0.0),
                "published_at": item.get("published_at") or "",
            }
            for item in stock_sent.get("articles", [])
        ]
        return {
            "symbol": stock_sent["symbol"],
            "name": stock_sent["company_name"],
            "overall_sentiment": stock_sent["overall_label"],
            "overall_score": stock_sent["overall_score"],
            "items": items,
        }

    async def get_market_sentiment(self) -> dict[str, Any]:
        """Compute overall Indian equity market mood (NIFTY 50 / Sensex / RBI macro) with caching."""
        cache_key = "sentiment:market:india"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        with self._tracer.start_as_current_span("sentiment.get_market_sentiment") as span:
            try:
                articles = await self._fetch_rss_items(
                    '"NIFTY 50" OR "Sensex" OR "Indian stock market" NSE BSE',
                    limit=self.max_news_items,
                )
            except Exception as exc:
                span.record_exception(exc)
                logger.error("Failed fetching market news RSS: %s", exc)
                articles = []
            if not articles:
                result = {
                    "market": "India (NSE/BSE)",
                    "overall_label": "neutral",
                    "overall_score": 0.0,
                    "market_mood": "Neutral",
                    "article_count": 0,
                    "breakdown": {"positive": 0, "negative": 0, "neutral": 0},
                    "articles": [],
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                }
                self.cache.set(cache_key, result, ttl=self.cache_ttl)
                return result

            scored = await self._score_articles(articles)
            avg_score = round(
                max(-1.0, min(1.0, sum(item["score"] for item in scored) / len(scored))),
                4,
            )
            label = _classify_score(avg_score)
            mood_map = {"positive": "Bullish", "negative": "Bearish", "neutral": "Neutral"}
            breakdown = {
                "positive": sum(1 for item in scored if item["label"] == "positive"),
                "negative": sum(1 for item in scored if item["label"] == "negative"),
                "neutral": sum(1 for item in scored if item["label"] == "neutral"),
            }

            result = {
                "market": "India (NSE/BSE)",
                "overall_label": label,
                "overall_score": avg_score,
                "market_mood": mood_map[label],
                "article_count": len(scored),
                "breakdown": breakdown,
                "articles": scored,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
            self.cache.set(cache_key, result, ttl=self.cache_ttl)
            return result
