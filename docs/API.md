# NiftyAI API Documentation

Complete HTTP REST and WebSocket reference for the **NiftyAI** FastAPI backend.

- **Local Base URL:** `http://localhost:8000`
- **Frontend Proxy URL (Dev):** `http://localhost:5173` (`/api/*` and `/ws/*` are proxied automatically to port `8000` by `frontend/vite.config.js`)
- **Interactive Swagger UI:** `http://localhost:8000/docs`
- **ReDoc Specification:** `http://localhost:8000/redoc`

---

## General Conventions

### Symbol Format
All endpoints accept NSE Nifty 50 symbols either with or without the `.NS` suffix (case-insensitive):
- `RELIANCE` → normalized to `RELIANCE.NS`
- `tcs.ns` → normalized to `TCS.NS`
- `HDFCBANK` → normalized to `HDFCBANK.NS`

### Currency & Timezones
- Prices and targets are denominated in **INR (`₹`)** unless stated otherwise.
- Timestamps use **ISO 8601 UTC (`Z`)** in API responses; market trading dates follow **IST (`Asia/Kolkata`)**.

### Standard Headers
| Header | Direction | Description |
| :--- | :--- | :--- |
| `Content-Type` | Request / Response | `application/json` |
| `X-Request-ID` | Response | Unique correlation ID attached to every HTTP response and Cloud Trace span |

---

## REST Endpoints Overview

| Method | Path | Summary |
| :--- | :--- | :--- |
| `GET` | `/health` | Health & readiness check |
| `GET` | `/api/stocks` | List Nifty 50 stocks with latest quotes & ratings |
| `GET` | `/api/stocks/{symbol}` | Detailed quote, company info & fundamentals |
| `GET` | `/api/stocks/{symbol}/history` | Historical OHLCV series |
| `GET` | `/api/stocks/{symbol}/technicals` | Computed technical indicators |
| `GET` | `/api/forecasts/{symbol}` | 12-week BigQuery ML TimesFM forecast |
| `POST` | `/api/forecasts/{symbol}/refresh` | Recompute & cache TimesFM forecast |
| `GET` | `/api/sentiment/{symbol}` | Stock-level news & sentiment analysis |
| `GET` | `/api/sentiment/market` | Overall Nifty 50 market mood & sector breakdown |
| `GET` | `/api/recommendations/{symbol}` | AI-synthesized recommendation for a stock |
| `GET` | `/api/recommendations` | Ranked screener of Nifty 50 recommendations |
| `POST` | `/api/chat` | Synchronous single-turn agent query |
| `WS` | `/ws/agent` | Interactive real-time agent WebSocket |

---

## Endpoint Reference

### 1. Health Check

#### `GET /health`
Returns service liveness and downstream readiness for BigQuery and the ADK Gemini runtime.

- **Query / Path Parameters:** None
- **Status Codes:** `200 OK`, `503 Service Unavailable`

**Example Response (`200 OK`):**
```json
{
  "status": "healthy",
  "service": "niftyai-backend",
  "version": "1.0.0",
  "timestamp": "2026-11-28T13:52:25Z",
  "dependencies": {
    "bigquery": {
      "status": "up",
      "latency_ms": 42
    },
    "adk_runtime": {
      "status": "up",
      "model": "gemini-2.5-flash"
    }
  }
}
```

---

### 2. List Nifty 50 Stocks

#### `GET /api/stocks`
Retrieves all Nifty 50 stocks with latest closing/live price, daily change, sector classification, and latest cached recommendation badge.

- **Query Parameters:**
  - `sector` *(string, optional)* — Filter by sector (e.g., `Information Technology`, `Financial Services`, `Energy`)
  - `search` *(string, optional)* — Case-insensitive filter on symbol or company name
  - `sort_by` *(string, optional, default `symbol`)* — One of `symbol`, `change_pct`, `market_cap_cr`, `confidence`
  - `order` *(string, optional, default `asc`)* — `asc` or `desc`
  - `limit` *(int, optional, default `50`, max `50`)*
  - `offset` *(int, optional, default `0`)*
- **Status Codes:** `200 OK`, `422 Unprocessable Entity`

**Example Response (`200 OK`):**
```json
{
  "count": 2,
  "total": 50,
  "as_of": "2026-11-27T10:00:00Z",
  "items": [
    {
      "symbol": "RELIANCE.NS",
      "ticker": "RELIANCE",
      "company_name": "Reliance Industries Limited",
      "sector": "Energy",
      "last_price": 1318.45,
      "change": 18.90,
      "change_pct": 1.45,
      "volume": 8421500,
      "market_cap_cr": 1784200.5,
      "latest_signal": "BUY",
      "signal_confidence": 0.78
    },
    {
      "symbol": "TCS.NS",
      "ticker": "TCS",
      "company_name": "Tata Consultancy Services Limited",
      "sector": "Information Technology",
      "last_price": 4142.10,
      "change": -21.30,
      "change_pct": -0.51,
      "volume": 1954200,
      "market_cap_cr": 1498600.0,
      "latest_signal": "HOLD",
      "signal_confidence": 0.64
    }
  ]
}
```

---

### 3. Get Stock Details & Fundamentals

#### `GET /api/stocks/{symbol}`
Returns full company metadata, latest price quote, and fundamental valuation ratios.

- **Path Parameters:**
  - `symbol` *(string, required)* — Nifty 50 symbol (e.g., `RELIANCE` or `RELIANCE.NS`)
- **Status Codes:** `200 OK`, `404 Not Found`, `502 Bad Gateway`

**Example Response (`200 OK`):**
```json
{
  "symbol": "RELIANCE.NS",
  "ticker": "RELIANCE",
  "company_name": "Reliance Industries Limited",
  "exchange": "NSE",
  "currency": "INR",
  "sector": "Energy",
  "industry": "Oil & Gas Refining & Marketing",
  "quote": {
    "last_price": 1318.45,
    "open": 1302.00,
    "high": 1324.80,
    "low": 1299.50,
    "prev_close": 1299.55,
    "change": 18.90,
    "change_pct": 1.45,
    "volume": 8421500,
    "week_52_high": 1608.80,
    "week_52_low": 1217.00,
    "updated_at": "2026-11-27T10:00:00Z"
  },
  "fundamentals": {
    "market_cap_cr": 1784200.5,
    "pe_ratio": 25.8,
    "pb_ratio": 2.18,
    "roe_pct": 9.4,
    "debt_to_equity": 0.42,
    "dividend_yield_pct": 0.38,
    "eps_ttm": 51.10,
    "beta": 1.07
  }
}
```

---

### 4. Get Historical OHLCV Series

#### `GET /api/stocks/{symbol}/history`
Returns historical candlestick OHLCV data sourced from BigQuery (and supplemented with latest intraday/EOD bars).

- **Path Parameters:**
  - `symbol` *(string, required)*
- **Query Parameters:**
  - `period` *(string, optional, default `1y`)* — `1m`, `3m`, `6m`, `1y`, `3y`, `5y`
  - `interval` *(string, optional, default `1d`)* — `1d` (daily) or `1wk` (weekly)
- **Status Codes:** `200 OK`, `404 Not Found`, `422 Unprocessable Entity`

**Example Response (`200 OK`):**
```json
{
  "symbol": "RELIANCE.NS",
  "period": "1y",
  "interval": "1d",
  "count": 2,
  "candles": [
    {
      "date": "2026-11-26",
      "open": 1291.00,
      "high": 1304.25,
      "low": 1288.40,
      "close": 1299.55,
      "adj_close": 1299.55,
      "volume": 6812300
    },
    {
      "date": "2026-11-27",
      "open": 1302.00,
      "high": 1324.80,
      "low": 1299.50,
      "close": 1318.45,
      "adj_close": 1318.45,
      "volume": 8421500
    }
  ]
}
```

---

### 5. Get Technical Indicators

#### `GET /api/stocks/{symbol}/technicals`
Computes momentum, trend, and volatility indicators over historical OHLCV data.

- **Path Parameters:**
  - `symbol` *(string, required)*
- **Query Parameters:**
  - `lookback_days` *(int, optional, default `250`, min `60`, max `1250`)*
- **Status Codes:** `200 OK`, `404 Not Found`, `422 Unprocessable Entity`

**Example Response (`200 OK`):**
```json
{
  "symbol": "RELIANCE.NS",
  "as_of_date": "2026-11-27",
  "last_close": 1318.45,
  "indicators": {
    "rsi_14": 58.42,
    "macd": {
      "macd_line": 9.84,
      "signal_line": 6.12,
      "histogram": 3.72
    },
    "moving_averages": {
      "sma_20": 1294.60,
      "sma_50": 1281.15,
      "sma_200": 1345.90,
      "ema_12": 1303.20,
      "ema_26": 1293.36
    },
    "bollinger_bands_20_2": {
      "upper": 1338.10,
      "middle": 1294.60,
      "lower": 1251.10
    },
    "atr_14": 24.35,
    "volume_sma_20": 7105400,
    "relative_volume": 1.19
  },
  "signals": {
    "trend_short_term": "BULLISH",
    "trend_long_term": "NEUTRAL",
    "momentum": "BULLISH",
    "composite_bias": "BULLISH",
    "technical_score": 0.68
  }
}
```

---

### 6. Get 12-Week TimesFM Forecast

#### `GET /api/forecasts/{symbol}`
Returns the 12-week probabilistic forecast produced by BigQuery ML `AI.FORECAST` (`TimesFM`), including 95% confidence bounds and expected return metrics.

- **Path Parameters:**
  - `symbol` *(string, required)*
- **Query Parameters:**
  - `horizon_weeks` *(int, optional, default `12`, min `1`, max `24`)*
- **Status Codes:** `200 OK`, `404 Not Found`, `422 Unprocessable Entity`, `503 Service Unavailable`

**Example Response (`200 OK`):**
```json
{
  "symbol": "RELIANCE.NS",
  "model": "BigQuery ML AI.FORECAST (TimesFM 2.5)",
  "horizon_weeks": 12,
  "confidence_level": 0.95,
  "generated_at": "2026-11-28T04:15:00Z",
  "baseline_close": 1318.45,
  "projected_end_price": 1396.20,
  "expected_change_pct": 5.90,
  "direction": "BULLISH",
  "points": [
    {
      "week": 1,
      "forecast_date": "2026-12-04",
      "predicted_close": 1326.10,
      "lower_bound_95": 1288.40,
      "upper_bound_95": 1363.80
    },
    {
      "week": 2,
      "forecast_date": "2026-12-11",
      "predicted_close": 1333.85,
      "lower_bound_95": 1279.10,
      "upper_bound_95": 1388.60
    }
  ]
}
```

---

### 7. Refresh TimesFM Forecast

#### `POST /api/forecasts/{symbol}/refresh`
Triggers a fresh BigQuery ML `AI.FORECAST` computation for the requested stock and updates the cached table `nifty50_forecasts`.

- **Path Parameters:**
  - `symbol` *(string, required)*
- **Request Body (JSON, optional):**
  ```json
  {
    "horizon_weeks": 12,
    "confidence_level": 0.95
  }
  ```
- **Status Codes:** `200 OK`, `404 Not Found`, `422 Unprocessable Entity`, `503 Service Unavailable`

**Example Response (`200 OK`):**
```json
{
  "symbol": "RELIANCE.NS",
  "status": "refreshed",
  "horizon_weeks": 12,
  "generated_at": "2026-11-28T13:55:10Z",
  "bigquery_job_id": "bquxjob_48c9a12f_193a",
  "projected_end_price": 1396.20,
  "expected_change_pct": 5.90
}
```

---

### 8. Get Stock Sentiment

#### `GET /api/sentiment/{symbol}`
Returns aggregated financial news sentiment, polarity score (`-1.0` to `+1.0`), key market catalysts, and analyzed articles for a specific Nifty 50 stock.

- **Path Parameters:**
  - `symbol` *(string, required)*
- **Query Parameters:**
  - `days` *(int, optional, default `7`, min `1`, max `30`)*
  - `limit` *(int, optional, default `10`, max `50`)*
- **Status Codes:** `200 OK`, `404 Not Found`

**Example Response (`200 OK`):**
```json
{
  "symbol": "RELIANCE.NS",
  "window_days": 7,
  "sentiment_score": 0.46,
  "mood": "POSITIVE",
  "article_count": 14,
  "key_catalysts": [
    "Strong retail & digital telecom ARPU expansion",
    "Stable gross refining margins amid crude moderation"
  ],
  "articles": [
    {
      "title": "Reliance Jio subscriber momentum lifts Q3 street estimates",
      "source": "Economic Times Markets",
      "published_at": "2026-11-27T08:30:00Z",
      "url": "https://example.com/news/reliance-jio-arpu",
      "polarity": 0.62,
      "label": "POSITIVE"
    }
  ],
  "analyzed_at": "2026-11-28T05:00:00Z"
}
```

---

### 9. Get Overall Market Sentiment

#### `GET /api/sentiment/market`
Returns macro Nifty 50 sentiment, advance/decline breadth, and sector-level mood breakdown.

- **Query Parameters:** None
- **Status Codes:** `200 OK`, `503 Service Unavailable`

**Example Response (`200 OK`):**
```json
{
  "index": "NIFTY 50",
  "nifty_level": 24385.60,
  "change_pct": 0.64,
  "overall_mood": "CAUTIOUSLY_BULLISH",
  "market_sentiment_score": 0.34,
  "breadth": {
    "advances": 34,
    "declines": 15,
    "unchanged": 1
  },
  "sector_sentiment": [
    { "sector": "Information Technology", "score": 0.52, "mood": "POSITIVE" },
    { "sector": "Financial Services", "score": 0.41, "mood": "POSITIVE" },
    { "sector": "Metals & Mining", "score": -0.18, "mood": "CAUTIOUS" }
  ],
  "updated_at": "2026-11-28T05:00:00Z"
}
```

---

### 10. Get Stock AI Recommendation

#### `GET /api/recommendations/{symbol}`
Returns the multi-agent synthesized investment intelligence rating (`STRONG_BUY`, `BUY`, `HOLD`, `SELL`, `STRONG_SELL`), sub-score breakdown, target range, and risk factors.

- **Path Parameters:**
  - `symbol` *(string, required)*
- **Query Parameters:**
  - `refresh` *(bool, optional, default `false`)* — Re-run live ADK recommendation synthesis instead of returning the latest cached snapshot
- **Status Codes:** `200 OK`, `404 Not Found`, `503 Service Unavailable`

**Example Response (`200 OK`):**
```json
{
  "symbol": "RELIANCE.NS",
  "rating": "BUY",
  "confidence": 0.78,
  "current_price": 1318.45,
  "target_price_12w": 1396.00,
  "stop_loss_reference": 1265.00,
  "component_scores": {
    "technical": 0.68,
    "forecast": 0.74,
    "sentiment": 0.46,
    "fundamental": 0.62
  },
  "bull_case": [
    "Price reclaimed 20-day and 50-day SMAs with positive MACD crossover.",
    "TimesFM projects +5.90% 12-week upside with rising median trajectory.",
    "Positive telecom/retail news flow supports earnings visibility."
  ],
  "bear_case_risks": [
    "Price remains below 200-day SMA (₹1345.90), creating overhead resistance.",
    "Global crude volatility could compress O2C margins."
  ],
  "summary": "Balanced bullish setup supported by momentum recovery and constructive 12-week TimesFM trajectory.",
  "disclaimer": "Educational and research analysis only. Not SEBI-registered investment advice.",
  "generated_at": "2026-11-28T05:10:00Z"
}
```

---

### 11. List Recommendations Screener

#### `GET /api/recommendations`
Lists ranked AI recommendations across all Nifty 50 stocks.

- **Query Parameters:**
  - `signal` *(string, optional)* — Filter by `STRONG_BUY`, `BUY`, `HOLD`, `SELL`, `STRONG_SELL`
  - `min_confidence` *(float, optional, default `0.0`, range `0.0`–`1.0`)*
  - `limit` *(int, optional, default `50`, max `50`)*
- **Status Codes:** `200 OK`, `422 Unprocessable Entity`

**Example Response (`200 OK`):**
```json
{
  "count": 2,
  "items": [
    {
      "symbol": "RELIANCE.NS",
      "rating": "BUY",
      "confidence": 0.78,
      "current_price": 1318.45,
      "target_price_12w": 1396.00,
      "expected_change_pct": 5.90,
      "generated_at": "2026-11-28T05:10:00Z"
    },
    {
      "symbol": "ICICIBANK.NS",
      "rating": "BUY",
      "confidence": 0.75,
      "current_price": 1304.20,
      "target_price_12w": 1372.50,
      "expected_change_pct": 5.24,
      "generated_at": "2026-11-28T05:10:00Z"
    }
  ]
}
```

---

### 12. Synchronous Agent Chat

#### `POST /api/chat`
Stateless/session-aware REST alternative to `/ws/agent` for single-turn natural-language requests or automated integrations.

- **Request Body (JSON):**
  ```json
  {
    "message": "Analyze RELIANCE",
    "session_id": "sess_01jb8x9k2m"
  }
  ```
- **Status Codes:** `200 OK`, `422 Unprocessable Entity`, `503 Service Unavailable`

**Example Response (`200 OK`):**
```json
{
  "session_id": "sess_01jb8x9k2m",
  "role": "agent",
  "content": "### Reliance Industries (RELIANCE.NS) — AI Intelligence Summary\n- **Rating:** BUY (Confidence: 78%)\n- **Technicals:** RSI(14) at 58.4, MACD bullish crossover above signal line...\n- **12-Week TimesFM Forecast:** ₹1,396.20 (+5.90%, 95% CI: ₹1,288–₹1,482)\n- **Sentiment:** Positive (+0.46) driven by Jio ARPU momentum.",
  "agents_invoked": [
    "niftyai_orchestrator",
    "technical_fundamental_agent",
    "timesfm_forecast_agent",
    "market_sentiment_agent",
    "recommendation_synthesis_agent"
  ],
  "timestamp": "2026-11-28T13:56:04Z"
}
```

---

## WebSocket Protocol: `/ws/agent`

The real-time conversational agent endpoint allows persistent, low-latency, multi-turn interaction with the **ADK Orchestrator**.

### Connection Details
- **Direct Backend URL:** `ws://localhost:8000/ws/agent`
- **Via Vite Dev Proxy:** `ws://localhost:5173/ws/agent`
- **Optional Query Params:**
  - `session_id` *(string, optional)* — Resume an existing conversation session; if omitted, the server generates one and binds it for the WebSocket lifetime.
  - `symbol` *(string, optional)* — Default active ticker context (e.g., `RELIANCE.NS`) when viewing a stock detail page.

### Client → Server Payload (Send)

Minimum required JSON message:
```json
{
  "message": "Analyze RELIANCE"
}
```

Optional contextual fields supported by the protocol:
```json
{
  "message": "Compare its 12-week forecast with TCS",
  "symbol": "RELIANCE.NS"
}
```

### Server → Client Payload (Receive)

Canonical agent response frame:
```json
{
  "role": "agent",
  "content": "### Reliance Industries (RELIANCE.NS) — Multi-Agent Analysis\n\n**Verdict:** `BUY` (Confidence: `78%`)\n\n1. **Technical & Fundamental Snapshot:** Last Close `₹1,318.45` (+1.45%), RSI-14 `58.42` (constructive momentum), MACD bullish crossover...\n2. **TimesFM 12-Week Forecast:** Target `₹1,396.20` (`+5.90%`), 95% interval `₹1,288.40 – ₹1,482.10`.\n3. **Sentiment:** `POSITIVE` (`+0.46`) on telecom & retail growth.\n\n*Disclaimer: Educational research only, not financial advice.*",
  "timestamp": "2026-11-28T13:56:12Z"
}
```

#### Optional Status / Error Frames
While an agent pipeline executes, the backend may emit intermediate status frames (if enabled on the connection) or standardized error frames:

- **Status Frame (Progress Update):**
  ```json
  {
    "role": "system",
    "event": "agent_progress",
    "agent": "timesfm_forecast_agent",
    "content": "Running BigQuery ML AI.FORECAST for RELIANCE.NS...",
    "timestamp": "2026-11-28T13:56:09Z"
  }
  ```
- **Error Frame (Invalid JSON / Empty Message / Upstream Failure):**
  ```json
  {
    "role": "error",
    "code": "INVALID_MESSAGE",
    "content": "Field 'message' must be a non-empty string.",
    "timestamp": "2026-11-28T13:56:10Z"
  }
  ```

### WebSocket Lifecycle & Client Example

```javascript
const ws = new WebSocket("ws://localhost:8000/ws/agent");

ws.onopen = () => {
  ws.send(JSON.stringify({ message: "Analyze RELIANCE" }));
};

ws.onmessage = (event) => {
  const payload = JSON.parse(event.data);
  if (payload.role === "agent") {
    console.log(`[${payload.timestamp}] Agent:`, payload.content);
  }
};

ws.onerror = (err) => console.error("WebSocket error:", err);
ws.onclose = (event) => console.log("Closed:", event.code, event.reason);
```

---

## Error Response Format

All HTTP `4xx` and `5xx` errors (including validation errors normalized by FastAPI exception handlers) return a consistent JSON structure:

```json
{
  "error": {
    "code": "SYMBOL_NOT_FOUND",
    "message": "Ticker 'INVALID' is not a recognized Nifty 50 constituent.",
    "status": 404,
    "request_id": "req_9f82c1a4e0b1",
    "timestamp": "2026-11-28T13:52:25Z",
    "details": {
      "input_symbol": "INVALID",
      "hint": "Use GET /api/stocks to view supported NSE Nifty 50 symbols."
    }
  }
}
```

### Standard HTTP Status & Error Codes

| HTTP Status | Error `code` | Cause |
| :---: | :--- | :--- |
| `400` | `BAD_REQUEST` | Malformed parameters or invalid date/horizon combination |
| `404` | `SYMBOL_NOT_FOUND` | Requested ticker is not in the Nifty 50 universe or has no stored data |
| `422` | `VALIDATION_ERROR` | Request query/path/body failed Pydantic schema validation |
| `429` | `RATE_LIMIT_EXCEEDED` | Upstream market/LLM rate limit temporarily exceeded |
| `502` | `UPSTREAM_DATA_ERROR` | `yfinance` or external financial news source returned an error |
| `503` | `SERVICE_UNAVAILABLE` | BigQuery or Gemini Vertex AI runtime unavailable |
| `500` | `INTERNAL_SERVER_ERROR` | Unhandled server exception (logged with `request_id` in Cloud Logging) |
