"""Market Sentiment Analysis Agent for the Indian Stock Market.

Provides Google ADK agent and asynchronous FunctionTools that fetch recent
financial news from Google News RSS feeds using httpx and BeautifulSoup, and
classify sentiment scores (-1.0 very bearish to +1.0 very bullish) using
Vertex AI Gemini generative models.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import os
import re
from typing import Any
from urllib.parse import quote_plus

from bs4 import BeautifulSoup
from google.adk.agents import Agent
from google.adk.tools import FunctionTool
import httpx
import vertexai
from vertexai.generative_models import GenerationConfig, GenerativeModel

try:
    from .analysis_agent import NIFTY_50_COMPANIES, normalize_nse_symbol
except ImportError:
    try:
        from analysis_agent import NIFTY_50_COMPANIES, normalize_nse_symbol  # type: ignore[no-redef]
    except ImportError:
        NIFTY_50_COMPANIES = {}

        def normalize_nse_symbol(symbol: str) -> tuple[str, str]:  # type: ignore[misc]
            cleaned = symbol.strip().upper()
            if not cleaned:
                raise ValueError("Stock symbol must be a non-empty string.")
            if cleaned.startswith("^"):
                return cleaned, cleaned
            if cleaned.endswith((".NS", ".BO")):
                return cleaned.rsplit(".", 1)[0], cleaned
            return cleaned, f"{cleaned}.NS"


logger = logging.getLogger(__name__)

MODEL_NAME = "gemini-2.0-flash"
GOOGLE_NEWS_RSS_BASE = "https://news.google.com/rss/search"
DEFAULT_VERTEX_LOCATION = "us-central1"

BULLISH_TERMS: set[str] = {
    "surge",
    "surges",
    "rally",
    "rallies",
    "gain",
    "gains",
    "profit",
    "growth",
    "beat",
    "beats",
    "upgrade",
    "upgraded",
    "outperform",
    "buy",
    "bullish",
    "record",
    "high",
    "expansion",
    "acquisition",
    "dividend",
    "strong",
    "breakout",
    "inflow",
    "inflows",
    "optimism",
    "rebound",
}

BEARISH_TERMS: set[str] = {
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
    "underperform",
    "sell",
    "bearish",
    "slump",
    "decline",
    "declines",
    "weak",
    "probe",
    "penalty",
    "fraud",
    "outflow",
    "outflows",
    "crash",
    "concern",
    "risk",
    "headwind",
}

_vertex_initialized = False


def _score_to_label(score: float) -> str:
    """Map numeric sentiment score in [-1.0, 1.0] to a categorical label."""
    if score >= 0.45:
        return "very_bullish"
    if score >= 0.15:
        return "bullish"
    if score <= -0.45:
        return "very_bearish"
    if score <= -0.15:
        return "bearish"
    return "neutral"


def _clamp_score(value: Any, default: float = 0.0) -> float:
    """Clamp numeric sentiment score strictly into [-1.0, 1.0]."""
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return default
    return round(max(-1.0, min(1.0, numeric)), 3)


def _clean_html_snippet(raw_html: str) -> str:
    """Strip HTML tags from RSS description text."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def parse_google_news_rss(xml_content: str, max_items: int = 15) -> list[dict[str, str]]:
    """Parse Google News RSS XML into structured article dictionaries."""
    if not xml_content or not xml_content.strip():
        return []

    try:
        soup = BeautifulSoup(xml_content, "xml")
        items = soup.find_all("item")
    except Exception:
        soup = BeautifulSoup(xml_content, "html.parser")
        items = soup.find_all("item")

    articles: list[dict[str, str]] = []
    for item in items[:max_items]:
        title_tag = item.find("title")
        link_tag = item.find("link")
        pub_tag = item.find("pubDate") or item.find("pubdate")
        source_tag = item.find("source")
        desc_tag = item.find("description")

        title = title_tag.get_text(strip=True) if title_tag else ""
        if not title:
            continue

        link = link_tag.get_text(strip=True) if link_tag else ""
        published_at = pub_tag.get_text(strip=True) if pub_tag else ""
        source = source_tag.get_text(strip=True) if source_tag else ""
        summary = _clean_html_snippet(desc_tag.get_text() if desc_tag else "")

        articles.append(
            {
                "title": title,
                "source": source,
                "published_at": published_at,
                "link": link,
                "snippet": summary[:300],
            }
        )
    return articles


async def _fetch_google_news_rss(query: str, max_items: int = 15) -> list[dict[str, str]]:
    """Fetch and parse recent India-focused Google News RSS items asynchronously."""
    encoded_query = quote_plus(query)
    url = f"{GOOGLE_NEWS_RSS_BASE}?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(15.0),
        follow_redirects=True,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (compatible; NiftyAI/1.0; +https://nseindia.com)"
            )
        },
    ) as client:
        response = await client.get(url)
        response.raise_for_status()
        return parse_google_news_rss(response.text, max_items=max_items)


def _strip_json_fences(raw_text: str) -> str:
    """Remove optional markdown code fences around JSON output."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _init_vertexai_if_needed() -> None:
    """Initialize Vertex AI once from environment configuration."""
    global _vertex_initialized
    if _vertex_initialized:
        return
    project = (
        os.getenv("VERTEXAI_PROJECT")
        or os.getenv("GOOGLE_CLOUD_PROJECT")
        or os.getenv("GCP_PROJECT")
    )
    location = os.getenv("VERTEXAI_LOCATION") or os.getenv(
        "GOOGLE_CLOUD_LOCATION", DEFAULT_VERTEX_LOCATION
    )
    if project:
        vertexai.init(project=project, location=location)
    else:
        vertexai.init(location=location)
    _vertex_initialized = True


def _lexicon_sentiment_fallback(
    subject: str, articles: list[dict[str, Any]], reason: str
) -> dict[str, Any]:
    """Deterministic financial keyword scorer used if Vertex AI / Gemini is unconfigured."""
    scored_articles: list[dict[str, Any]] = []
    scores: list[float] = []

    for article in articles:
        text = f"{article.get('title', '')} {article.get('snippet', '')}".lower()
        tokens = set(re.findall(r"[a-z]+", text))
        pos_hits = len(tokens & BULLISH_TERMS)
        neg_hits = len(tokens & BEARISH_TERMS)
        total = pos_hits + neg_hits
        score = round((pos_hits - neg_hits) / total, 3) if total > 0 else 0.0
        scores.append(score)
        scored_articles.append(
            {
                **article,
                "sentiment_score": score,
                "sentiment_label": _score_to_label(score),
            }
        )

    overall = round(sum(scores) / len(scores), 3) if scores else 0.0
    return {
        "overall_score": overall,
        "sentiment_label": _score_to_label(overall),
        "key_themes": [f"Keyword-based fallback analysis for {subject}"],
        "summary": (
            f"Evaluated {len(scored_articles)} recent headlines for {subject} using "
            f"financial lexicon fallback ({reason})."
        ),
        "articles": scored_articles,
        "scoring_method": "lexicon_fallback",
        "warning": reason,
    }


async def _classify_with_vertex_gemini(
    subject: str, articles: list[dict[str, str]], mode: str = "stock"
) -> dict[str, Any]:
    """Classify article sentiment with Vertex AI Gemini (and clean fallbacks)."""
    if not articles:
        return {
            "overall_score": 0.0,
            "sentiment_label": "neutral",
            "key_themes": [],
            "summary": f"No recent news articles found for {subject}.",
            "articles": [],
            "scoring_method": "none",
        }

    headlines_payload = [
        {
            "index": idx,
            "title": art["title"],
            "source": art["source"],
            "published_at": art["published_at"],
            "snippet": art["snippet"],
        }
        for idx, art in enumerate(articles)
    ]

    prompt = (
        f"You are an Indian equity market sentiment analyst covering NSE/BSE.\n"
        f"Analyze the following recent news items for '{subject}' ({mode} context).\n"
        f"Score each article from -1.0 (very bearish) to +1.0 (very bullish), where 0.0 is neutral.\n"
        f"Return STRICT JSON matching this schema:\n"
        f"{{\n"
        f'  "overall_score": <float between -1.0 and 1.0>,\n'
        f'  "key_themes": [<3 to 5 concise driver strings>],\n'
        f'  "summary": "<2-3 sentence synthesis of news sentiment>",\n'
        f'  "article_scores": [{{"index": <int>, "score": <float>, "rationale": "<brief phrase>"}}]\n'
        f"}}\n\n"
        f"News items:\n{json.dumps(headlines_payload, ensure_ascii=False)}"
    )

    raw_response_text: str | None = None
    scoring_method = "vertexai_gemini"

    try:
        _init_vertexai_if_needed()
        model = GenerativeModel(MODEL_NAME)
        generation_config = GenerationConfig(
            temperature=0.1,
            response_mime_type="application/json",
        )
        response = await model.generate_content_async(
            prompt, generation_config=generation_config
        )
        raw_response_text = response.text
    except Exception as vertex_exc:
        logger.warning(
            "Vertex AI Gemini sentiment classification unavailable (%s); trying google-genai.",
            vertex_exc,
        )
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if api_key:
            try:
                from google import genai
                from google.genai import types as genai_types

                client = genai.Client(api_key=api_key)
                resp = await client.aio.models.generate_content(
                    model=MODEL_NAME,
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        temperature=0.1,
                        response_mime_type="application/json",
                    ),
                )
                raw_response_text = resp.text
                scoring_method = "google_genai"
            except Exception as genai_exc:
                return _lexicon_sentiment_fallback(
                    subject,
                    articles,
                    reason=f"Vertex AI error: {vertex_exc}; Google GenAI error: {genai_exc}",
                )
        else:
            return _lexicon_sentiment_fallback(
                subject,
                articles,
                reason=f"Vertex AI unavailable ({vertex_exc})",
            )

    if not raw_response_text:
        return _lexicon_sentiment_fallback(
            subject, articles, reason="Empty response from Gemini model"
        )

    try:
        parsed = json.loads(_strip_json_fences(raw_response_text))
    except json.JSONDecodeError as json_exc:
        return _lexicon_sentiment_fallback(
            subject, articles, reason=f"Invalid Gemini JSON response: {json_exc}"
        )

    score_by_index: dict[int, tuple[float, str]] = {}
    for item in parsed.get("article_scores", []):
        if isinstance(item, dict) and "index" in item:
            try:
                idx = int(item["index"])
            except (TypeError, ValueError):
                continue
            score_by_index[idx] = (
                _clamp_score(item.get("score")),
                str(item.get("rationale", "")),
            )

    enriched_articles: list[dict[str, Any]] = []
    for idx, article in enumerate(articles):
        art_score, rationale = score_by_index.get(idx, (0.0, ""))
        enriched_articles.append(
            {
                **article,
                "sentiment_score": art_score,
                "sentiment_label": _score_to_label(art_score),
                "rationale": rationale,
            }
        )

    overall_score = _clamp_score(
        parsed.get("overall_score"),
        default=(
            round(
                sum(a["sentiment_score"] for a in enriched_articles)
                / len(enriched_articles),
                3,
            )
            if enriched_articles
            else 0.0
        ),
    )

    return {
        "overall_score": overall_score,
        "sentiment_label": _score_to_label(overall_score),
        "key_themes": [str(t) for t in parsed.get("key_themes", [])][:5],
        "summary": str(parsed.get("summary", "")).strip(),
        "articles": enriched_articles,
        "scoring_method": scoring_method,
    }


def _summarize_counts(articles: list[dict[str, Any]]) -> tuple[int, int, int]:
    """Count bullish, bearish, and neutral articles."""
    positive = sum(1 for a in articles if a.get("sentiment_score", 0.0) >= 0.15)
    negative = sum(1 for a in articles if a.get("sentiment_score", 0.0) <= -0.15)
    neutral = len(articles) - positive - negative
    return positive, negative, neutral


async def analyze_news_sentiment(symbol: str) -> dict[str, Any]:
    """Fetch recent Google News RSS articles for an NSE stock and classify sentiment.

    Args:
        symbol: NSE stock ticker (e.g., 'RELIANCE', 'TCS', 'HDFCBANK').

    Returns:
        Dictionary with overall sentiment score in [-1.0, 1.0], sentiment label,
        bullish/bearish/neutral counts, key themes, and scored articles.
    """
    try:
        clean_symbol, yf_symbol = normalize_nse_symbol(symbol)
        company_name = NIFTY_50_COMPANIES.get(clean_symbol, clean_symbol)

        if company_name != clean_symbol:
            query = f'"{company_name}" OR "{clean_symbol}" NSE stock India'
        else:
            query = f'"{clean_symbol}" NSE stock India'

        articles = await _fetch_google_news_rss(query=query, max_items=15)
        if not articles and company_name != clean_symbol:
            articles = await _fetch_google_news_rss(
                query=f"{company_name} share price", max_items=15
            )

        classification = await _classify_with_vertex_gemini(
            subject=f"{company_name} ({clean_symbol})",
            articles=articles,
            mode="single_stock",
        )
        scored_articles = classification.get("articles", [])
        pos, neg, neu = _summarize_counts(scored_articles)

        result: dict[str, Any] = {
            "status": "success",
            "symbol": clean_symbol,
            "yf_symbol": yf_symbol,
            "company_name": company_name,
            "overall_score": classification["overall_score"],
            "sentiment_label": classification["sentiment_label"],
            "article_count": len(scored_articles),
            "positive_count": pos,
            "negative_count": neg,
            "neutral_count": neu,
            "key_themes": classification["key_themes"],
            "summary": classification["summary"],
            "articles": scored_articles[:10],
            "scoring_method": classification["scoring_method"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if classification.get("warning"):
            result["warning"] = classification["warning"]
        return result
    except Exception as exc:
        logger.exception("Error in analyze_news_sentiment for %s", symbol)
        return {
            "status": "error",
            "symbol": symbol,
            "error": str(exc),
        }


async def get_market_mood() -> dict[str, Any]:
    """Assess overall Indian stock market sentiment from aggregated NSE/Nifty news.

    Fetches recent Indian equity market headlines covering Nifty 50, Sensex,
    RBI policy, and FII/DII flows via Google News RSS and scores sentiment
    from -1.0 (very bearish) to +1.0 (very bullish) using Gemini.

    Returns:
        Dictionary containing overall market mood label, score in [-1.0, 1.0],
        key macro drivers, and top headlines.
    """
    try:
        queries = [
            "Nifty 50 Sensex Indian stock market today",
            "NSE India stock market FII DII RBI",
        ]
        feed_results = await asyncio.gather(
            *(_fetch_google_news_rss(q, max_items=10) for q in queries),
            return_exceptions=True,
        )

        seen_titles: set[str] = set()
        merged_articles: list[dict[str, str]] = []
        for res in feed_results:
            if isinstance(res, Exception):
                logger.warning("Market mood RSS fetch partial error: %s", res)
                continue
            for art in res:
                key = art["title"].lower().strip()
                if key and key not in seen_titles:
                    seen_titles.add(key)
                    merged_articles.append(art)

        if not merged_articles:
            return {
                "status": "error",
                "error": "Unable to retrieve Indian stock market news feeds.",
            }

        classification = await _classify_with_vertex_gemini(
            subject="Indian Stock Market (Nifty 50 / Sensex)",
            articles=merged_articles[:18],
            mode="broad_market",
        )
        scored_articles = classification.get("articles", [])
        pos, neg, neu = _summarize_counts(scored_articles)
        overall = classification["overall_score"]

        mood_map = {
            "very_bullish": "Risk-On / Strongly Bullish",
            "bullish": "Cautiously Optimistic / Bullish",
            "neutral": "Neutral / Range-Bound",
            "bearish": "Cautious / Bearish",
            "very_bearish": "Risk-Off / Strongly Bearish",
        }
        mood_label = mood_map.get(classification["sentiment_label"], "Neutral")

        result: dict[str, Any] = {
            "status": "success",
            "market": "India (NSE Nifty 50 / BSE Sensex)",
            "overall_score": overall,
            "sentiment_label": classification["sentiment_label"],
            "market_mood": mood_label,
            "article_count": len(scored_articles),
            "positive_count": pos,
            "negative_count": neg,
            "neutral_count": neu,
            "key_macro_drivers": classification["key_themes"],
            "summary": classification["summary"],
            "top_headlines": scored_articles[:10],
            "scoring_method": classification["scoring_method"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if classification.get("warning"):
            result["warning"] = classification["warning"]
        return result
    except Exception as exc:
        logger.exception("Error in get_market_mood")
        return {
            "status": "error",
            "error": str(exc),
        }


analyze_news_sentiment_tool = FunctionTool(analyze_news_sentiment)
get_market_mood_tool = FunctionTool(get_market_mood)

SENTIMENT_AGENT_INSTRUCTION = """You are a Market Sentiment Analyst specializing in the Indian Stock Market (NSE Nifty 50 & BSE Sensex).

Your role:
- Analyze company-specific news sentiment using `analyze_news_sentiment`
- Gauge broad Indian equity market mood (FII/DII activity, RBI/macro headlines, global cues) using `get_market_mood`

Guidelines:
- Report the sentiment score strictly on the -1.0 (very bearish) to +1.0 (very bullish) scale alongside the categorical label.
- Highlight the primary bullish and bearish catalysts driving recent coverage, citing headline sources.
- Distinguish between short-term news noise and structural business catalysts.
- Remind users that news sentiment is one input among many and not financial advice.
"""


def create_sentiment_agent(model: str = MODEL_NAME) -> Agent:
    """Create a fresh stock_sentiment_agent instance."""
    return Agent(
        name="stock_sentiment_agent",
        model=model,
        description=(
            "Market sentiment analyst for Indian stocks; aggregates Google News RSS "
            "headlines and classifies bullish/bearish scores (-1.0 to +1.0) via Gemini."
        ),
        instruction=SENTIMENT_AGENT_INSTRUCTION,
        tools=[
            analyze_news_sentiment_tool,
            get_market_mood_tool,
        ],
    )


sentiment_agent: Agent = create_sentiment_agent()

__all__ = [
    "analyze_news_sentiment",
    "analyze_news_sentiment_tool",
    "create_sentiment_agent",
    "get_market_mood",
    "get_market_mood_tool",
    "parse_google_news_rss",
    "sentiment_agent",
]
