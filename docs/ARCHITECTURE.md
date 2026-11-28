# NiftyAI System Architecture

This document details the end-to-end software architecture, runtime data flows, multi-agent orchestration topology, BigQuery ML forecasting pipeline, observability instrumentation, and core engineering trade-offs behind **NiftyAI**.

---

## 1. System Architecture

NiftyAI follows a decoupled, cloud-native four-tier architecture optimized for low-latency interactive analysis of **NSE Nifty 50** equities in the **Google Cloud `asia-south1` (Mumbai)** region:

```mermaid
flowchart TB
    subgraph Client["Presentation Tier (Browser)"]
        UI["React 18 + Vite + Tailwind Dark UI"]
        Charts["Recharts Visualizations (Candles & Forecast Fan)"]
        RQ["TanStack React Query + Axios + WebSocket Client"]
        UI --> Charts
        UI --> RQ
    end

    subgraph Ingress["API & Streaming Tier (Cloud Run / Uvicorn)"]
        FastAPI["FastAPI Application"]
        REST["REST Routers (/api/stocks, /forecasts, /sentiment, /recommendations)"]
        WS["WebSocket Hub (/ws/agent)"]
        OTelMW["OpenTelemetry FastAPI Middleware"]
        FastAPI --> REST
        FastAPI --> WS
        FastAPI --> OTelMW
    end

    subgraph AgentTier["Agentic Intelligence Tier (Google ADK)"]
        Orch["Orchestrator Agent (LlmAgent)"]
        Analysis["Analysis Agent"]
        Forecast["Forecast Agent"]
        Sentiment["Sentiment Agent"]
        Recommend["Recommendation Agent"]
        Orch --> Analysis
        Orch --> Forecast
        Orch --> Sentiment
        Orch --> Recommend
    end

    subgraph DataTier["Data, ML & External Services Tier"]
        BQ[("BigQuery Warehouse (niftyai_market_data)")]
        BQML["BigQuery ML AI.FORECAST (TimesFM)"]
        YF["yfinance / NSE Market Feeds (.NS)"]
        News["Financial News API & RSS Feeds"]
        Gemini["Vertex AI / Gemini 2.5 Models"]
        Scheduler["Cloud Scheduler + Cloud Run Job (Daily EOD)"]
    end

    subgraph ObsTier["Observability Tier"]
        Trace["Cloud Trace"]
        Logging["Cloud Logging"]
        Monitoring["Cloud Monitoring & Alerts"]
    end

    RQ -->|"HTTP REST /api/*"| REST
    RQ -->|"WSS /ws/agent"| WS
    REST -->|"Direct Queries & Cached Reads"| BQ
    REST -->|"Single-Turn Query"| Orch
    WS -->|"Conversational Turn"| Orch

    Analysis -->|"OHLCV & Indicators"| YF
    Analysis -->|"Historical Query"| BQ
    Forecast -->|"AI.FORECAST SQL"| BQML
    BQML --> BQ
    Sentiment -->|"Headline Retrieval"| News
    AgentTier -->|"LLM Inference"| Gemini

    Scheduler -->|"16:00 IST Mon-Fri"| YF
    Scheduler -->|"Batch Load + Forecast Refresh"| BQ

    OTelMW -->|"OTLP Spans"| Trace
    FastAPI -->|"Structured JSON Logs"| Logging
    Trace --> Monitoring
    Logging --> Monitoring
```

---

## 2. End-to-End Data Flow

The sequence diagram below illustrates a full analytical interaction—such as a trader entering `"Analyze RELIANCE"` in the Agent Chat panel or loading the stock detail page:

```mermaid
sequenceDiagram
    actor User
    participant FE as React Frontend (Vite / Recharts)
    participant API as FastAPI Backend (/ws/agent & REST)
    participant Orch as ADK Orchestrator
    participant Tech as Analysis Agent
    participant Fore as Forecast Agent
    participant Sent as Sentiment Agent
    participant Rec as Recommendation Agent
    participant BQ as BigQuery / BQML (TimesFM)
    participant YF as yfinance (NSE)
    participant News as News / RSS Feeds

    User->>FE: Enter "Analyze RELIANCE"
    FE->>API: WS send {"message": "Analyze RELIANCE"}
    API->>Orch: Invoke ADK Runner with session_id
    Orch->>Orch: Normalize ticker "RELIANCE" -> "RELIANCE.NS"

    par Gather Specialist Signals
        Orch->>Tech: Run technical & fundamental analysis
        Tech->>BQ: Fetch 1Y historical OHLCV
        Tech->>YF: Fetch latest quote & fundamental ratios
        Tech-->>Orch: RSI, MACD, SMAs, P/E, ROE summary
    and
        Orch->>Fore: Run 12-week TimesFM forecast
        Fore->>BQ: Execute AI.FORECAST (TimesFM, horizon=12)
        BQ-->>Fore: Forecast values + 95% confidence bounds
        Fore-->>Orch: 12-week trajectory & trend slope
    and
        Orch->>Sent: Run news & market mood analysis
        Sent->>News: Fetch RELIANCE.NS & Nifty 50 headlines
        News-->>Sent: Recent articles & macro triggers
        Sent-->>Orch: Polarity score (-1..+1) & catalysts
    end

    Orch->>Rec: Synthesize all 3 specialist reports
    Rec-->>Orch: Rating (BUY/HOLD/SELL), confidence, targets, thesis
    Orch-->>API: Final structured markdown & metadata response
    API-->>FE: WS push {"role": "agent", "content": "...", "timestamp": "..."}
    FE-->>User: Render formatted analysis + interactive forecast overlays
```

---

## 3. Component Descriptions

### 3.1 Frontend (`frontend/`)

Built as a single-page dark-mode trading workstation using **React 18.3**, **Vite 5.4**, and **Tailwind CSS 3.4**:

- **Theme & Design System:** Configured in `frontend/tailwind.config.js` with custom semantic trading tokens (`trading.bg: #030712`, `trading.card: #111827`, `trading.elevated: #1F2937`, `trading.bullish: #10B981`, `trading.bearish: #EF4444`, `trading.neutral: #F59E0B`, `trading.primary: #3B82F6`, `trading.ai: #8B5CF6`).
- **Dev & Preview Proxy:** `frontend/vite.config.js` proxies `/api/*` to `http://localhost:8000` and `/ws/*` to `ws://localhost:8000` (`ws: true`) on both `vite` dev (`5173`) and `vite preview` (`4173`), eliminating local CORS friction.
- **Data Fetching & Caching:** `@tanstack/react-query` (`^5.59.0`) manages stale-while-revalidate caching, background refetching, and request deduplication via an `axios` client (`^1.7.7`).
- **Visualizations:** `recharts` (`^2.13.0`) renders OHLCV price trends, moving average overlays, RSI/MACD sub-charts, and 12-week TimesFM shaded confidence bands (`prediction_interval_lower_bound` to `prediction_interval_upper_bound`).
- **Agent Chat Interface:** Connects to `ws://localhost:8000/ws/agent` (or `wss://...` in production) to exchange JSON messages and display formatted multi-agent analyses with timestamps.

### 3.2 Backend API (`backend/app/`)

Built with **FastAPI** and **Uvicorn** running on **Python 3.12+**:

- **REST API Layer (`api/routes/`):** Exposes strongly typed endpoints validated by **Pydantic v2** schemas for market screeners, stock profiles, technical indicators, TimesFM forecasts, sentiment snapshots, and AI recommendations.
- **WebSocket Session Manager (`api/routes/chat.py`):** Maintains persistent per-connection sessions to the ADK `Runner` (`InMemorySessionService` locally or persistent session store in production), enabling contextual multi-turn follow-up queries.
- **Symbol Normalization & Validation:** Automatically maps user inputs (`RELIANCE`, `reliance`, `RELIANCE.NS`) against the canonical Nifty 50 constituent registry and rejects unknown symbols cleanly with structured `404` payloads.
- **CORS & Security Headers:** Restricts origins via `CORS_ORIGINS` and validates incoming WebSocket/HTTP payloads before passing prompts to LLM agents.

### 3.3 ADK Agents (`backend/app/agents/`)

Implemented using the **Google Agent Development Kit (`google-adk`)**:

- **Deterministic Tooling + Probabilistic Reasoning:** Quantitative tasks (RSI, MACD, Bollinger Bands, BigQuery SQL execution, ticker lookup) are executed by deterministic Python tools—never hallucinated by the LLM—while Gemini models interpret numerical results, weigh conflicting signals, and write clear explanations.
- **Hierarchical Orchestration:** A root **Orchestrator** delegates specialist work to **Analysis**, **Forecast**, **Sentiment**, and **Recommendation** agents. See [Agent Documentation](AGENTS.md) for prompt specs, tool signatures, and example dialogues.

### 3.4 BigQuery & BigQuery ML (`backend/app/services/`)

BigQuery serves as both the **historical analytical warehouse** and the **forecasting inference engine**:

- **`nifty50_daily_prices`:** Partitioned by `trade_date` (`DAY`) and clustered by `symbol`, storing 5+ years of daily OHLCV (`open`, `high`, `low`, `close`, `adj_close`, `volume`) for all 50 Nifty constituents plus the `^NSEI` benchmark index.
- **`nifty50_fundamentals`:** Latest valuation and profitability metrics (`pe_ratio`, `pb_ratio`, `roe`, `debt_to_equity`, `market_cap`, `dividend_yield`, `week_52_high`, `week_52_low`).
- **`nifty50_forecasts`:** Materialized cache of weekly 12-step TimesFM forecasts generated via `AI.FORECAST`, including 95% lower/upper bounds and generation metadata.
- **`nifty50_sentiment`:** Time-stamped headline sentiment aggregations and catalyst tags.

### 3.5 Data Ingestion Pipeline (`backend/scripts/`)

- **Initial Backfill (`load_initial_data.py`):** Pulls 5 years of historical daily data for all Nifty 50 symbols via `yfinance`, validates date alignment and null adjustments, and batch-loads into BigQuery.
- **Daily EOD Batch (`run_daily_ingestion.py`):** Scheduled via **Cloud Scheduler** at `16:00 IST` (Monday–Friday, 30 minutes after NSE closes at `15:30 IST`), appends daily OHLCV bars, refreshes fundamental snapshots, updates news sentiment, and regenerates stale 12-week TimesFM forecasts.

---

## 4. Agent Architecture

The multi-agent hierarchy ensures clear separation of concerns, modular testability, and controlled synthesis:

```mermaid
flowchart TD
    UserMsg["User Query (WebSocket / REST)"] --> Orch["Orchestrator Agent (niftyai_orchestrator)"]

    Orch -->|"Technicals & Fundamentals"| Analysis["Analysis Agent (technical_fundamental_agent)"]
    Orch -->|"12-Week Projections"| Forecast["Forecast Agent (timesfm_forecast_agent)"]
    Orch -->|"News & Market Mood"| Sentiment["Sentiment Agent (market_sentiment_agent)"]
    Orch -->|"Final Rating Synthesis"| Rec["Recommendation Agent (recommendation_synthesis_agent)"]

    Analysis --> T1["fetch_ohlcv_history"]
    Analysis --> T2["compute_technical_indicators"]
    Analysis --> T3["fetch_fundamentals"]

    Forecast --> T4["run_timesfm_forecast (BQ AI.FORECAST)"]
    Forecast --> T5["get_cached_forecast"]

    Sentiment --> T6["fetch_stock_news"]
    Sentiment --> T7["fetch_market_breadth_mood"]

    Rec --> T8["score_recommendation_matrix"]
```

---

## 5. BigQuery ML (TimesFM) Pipeline

NiftyAI leverages BigQuery ML's **`AI.FORECAST`** table-valued function powered by Google's **TimesFM** foundation model. Because TimesFM is pre-trained on billions of real-world time-series points, it produces accurate **zero-shot** multi-horizon forecasts without managing custom training clusters or per-stock hyperparameter tuning.

```mermaid
flowchart LR
    A["NSE EOD Market Data (yfinance)"] -->|"Python Ingestion Job"| B["Raw Staging / Validation (Pandas)"]
    B -->|"MERGE Idempotent Load"| C[("BigQuery: nifty50_daily_prices")]
    C -->|"Weekly Resampling CTE (Friday Close)"| D["BigQuery ML: AI.FORECAST (TimesFM, horizon=12)"]
    D -->|"forecast_value + 95% Bounds"| E[("BigQuery: nifty50_forecasts")]
    E -->|"Fast Read (< 200ms)"| F["FastAPI /api/forecasts/{symbol} & Forecast Agent"]
```

### How 12-Week Weekly Resampling Works

Stock exchanges close on weekends and Indian market holidays (e.g., Diwali, Republic Day), creating irregular daily gaps. Resampling daily closes to weekly Friday-aligned points ensures a clean, uniform cadence for the 12-week horizon:

```sql
WITH weekly_series AS (
  SELECT
    symbol,
    DATE_TRUNC(trade_date, WEEK(FRIDAY)) AS week_date,
    ARRAY_AGG(adj_close ORDER BY trade_date DESC LIMIT 1)[OFFSET(0)] AS weekly_close
  FROM `PROJECT_ID.niftyai_market_data.nifty50_daily_prices`
  WHERE symbol = @symbol
    AND trade_date >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 5 YEAR)
  GROUP BY symbol, week_date
)
SELECT
  symbol,
  forecast_timestamp AS forecast_date,
  ROUND(forecast_value, 2) AS predicted_close,
  ROUND(prediction_interval_lower_bound, 2) AS lower_bound_95,
  ROUND(prediction_interval_upper_bound, 2) AS upper_bound_95,
  confidence_level,
  ai_forecast_status
FROM AI.FORECAST(
  TABLE weekly_series,
  data_col => 'weekly_close',
  timestamp_col => 'week_date',
  id_cols => ['symbol'],
  model => 'TimesFM 2.5',
  horizon => 12,
  confidence_level => 0.95
)
ORDER BY forecast_date ASC;
```

### Pipeline Stages

1. **Idempotent Ingestion:** `run_daily_ingestion.py` uses BigQuery `MERGE` keyed on `(symbol, trade_date)` so retries never introduce duplicate bars.
2. **Weekly Aggregation:** Converts daily NSE trading bars into weekly closing prices over up to 260 weeks (~5 years) of context.
3. **Zero-Shot `AI.FORECAST`:** Invokes TimesFM across a single stock on-demand or across all 50 symbols in batch via `id_cols => ['symbol']`.
4. **Materialization & Serving:** Writes predictions into `nifty50_forecasts` with `generated_at` timestamps so UI chart loads return in milliseconds without re-invoking BQML on every page refresh.

---

## 6. Observability Stack

NiftyAI uses **OpenTelemetry** for vendor-neutral telemetry, exporting directly to Google Cloud Operations in production:

```mermaid
flowchart LR
    FastAPI["FastAPI + Uvicorn"] -->|"OTel Auto-Instrumentation"| SDK["OpenTelemetry SDK"]
    ADK["ADK Agent Turns & Tool Calls"] -->|"Custom Tracer Spans"| SDK
    BQ["BigQuery SQL Calls"] -->|"DB Query Spans"| SDK

    SDK -->|"CloudTraceSpanExporter"| CloudTrace["Google Cloud Trace"]
    Logger["Python Structlog / JSON Logger + trace_id"] -->|"Cloud Logging Handler"| CloudLog["Google Cloud Logging"]
    CloudTrace --> Dashboard["Cloud Monitoring Dashboards & Alerting"]
    CloudLog --> Dashboard
```

### Tracked Telemetry Dimensions

- **Distributed Trace Spans:**
  - `http.request` / `ws.agent.turn` (end-to-end request latency)
  - `adk.orchestrator.plan` (routing & synthesis overhead)
  - `adk.agent.<name>` (per-specialist latency for Analysis, Forecast, Sentiment, Recommendation)
  - `bigquery.ai_forecast` (BQML slot/execution duration and bytes billed)
  - `external.yfinance` & `external.news` (upstream API latency and retry counts)
- **Correlated Structured Logs:** Every log line embeds `trace_id`, `span_id`, `symbol`, `session_id`, and `agent_name`, enabling single-click jump from a slow Cloud Trace waterfall to exact JSON error logs in Cloud Logging.
- **Alert Policies:** Configured in Terraform for HTTP 5xx spikes (`> 2%`), P95 `/api/*` latency (`> 3s`), WebSocket error bursts, and daily Cloud Run EOD ingestion job failures.

---

## 7. Technology Choices and Rationale

| Decision Area | Choice | Rationale & Trade-Offs |
| :--- | :--- | :--- |
| **Agent Framework** | Google ADK (`google-adk`) | Native hierarchical `LlmAgent` + `AgentTool` abstractions, built-in session state management, clean Gemini Vertex AI integration, and straightforward span instrumentation compared to hand-rolled prompt loops. |
| **Forecasting Engine** | BigQuery ML `AI.FORECAST` (TimesFM) | Eliminates managing GPU VMs or training/retiring 50 per-stock ARIMA/LSTM pipelines; delivers calibrated 95% confidence bounds directly in SQL alongside historical data. Trade-off: requires internet/GCP connectivity and BigQuery quota. |
| **Backend API** | FastAPI + Uvicorn | Native `async`/`await` concurrency for parallel agent tool execution, built-in WebSocket support (`/ws/agent`), automatic OpenAPI docs, and strict Pydantic v2 contracts. |
| **Frontend Stack** | React 18 + Vite + Tailwind + Recharts + React Query | Rapid HMR development, tree-shaken bundles, declarative responsive financial charts (`Recharts`), and effortless polling/cache invalidation (`TanStack Query`) for market dashboards. |
| **Market Data Feed** | `yfinance` (`.NS` tickers) | Zero-cost, reliable access to NSE historical OHLCV, corporate actions (split/dividend adjusted close), and fundamental ratios suitable for EOD and swing analysis. *(Can be swapped for broker WebSockets like Zerodha Kite Connect for tick-level HFT needs.)* |
| **Compute & Deployment** | Cloud Run + Cloud Run Jobs (`asia-south1`) | Scale-to-zero serverless cost efficiency during off-market hours (evenings/weekends), native WebSocket support (up to 60 min timeout), and Mumbai (`asia-south1`) proximity to Indian users. |
| **Infrastructure as Code** | Terraform | Version-controlled, repeatable provisioning of BigQuery datasets, IAM service accounts, Secret Manager bindings, Cloud Scheduler triggers, and Cloud Run services across environments. |
