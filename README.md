# NiftyAI - Indian Stock Market Intelligence Platform

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React 18](https://img.shields.io/badge/React-18.3-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Google ADK](https://img.shields.io/badge/Google-ADK-4285F4?logo=google&logoColor=white)](https://google.github.io/adk-docs/)
[![BigQuery ML](https://img.shields.io/badge/BigQuery%20ML-TimesFM-669DF6?logo=googlecloud&logoColor=white)](https://cloud.google.com/bigquery/docs/timesfm-model)
[![License: MIT](https://img.shields.io/badge/License-MIT-10B981.svg)](#license)

## Overview

AI-powered stock market analysis platform for **NSE Nifty 50** stocks. NiftyAI combines **Google Agent Development Kit (ADK)** multi-agent reasoning, **TimesFM-based 12-week zero-shot time-series forecasting** via **BigQuery ML (`AI.FORECAST`)**, real-time **news and market sentiment analysis**, and classical **technical & fundamental indicators** to deliver transparent, evidence-backed **BUY / HOLD / SELL** intelligence through a dark-mode trading terminal interface.

> [!NOTE]
> For deep-dive specifications, explore [Architecture](docs/ARCHITECTURE.md), [API Reference](docs/API.md), [Setup & Deployment Guide](docs/SETUP.md), and [ADK Agent Guide](docs/AGENTS.md).

---

## Feature Highlights

- 🤖 **Multi-Agent AI Orchestration (Google ADK):** Coordinated specialist agents (`Orchestrator`, `Analysis`, `Forecast`, `Sentiment`, and `Recommendation`) collaborate to answer natural-language market queries via REST and real-time WebSockets.
- 📈 **12-Week TimesFM Forecasting via BigQuery ML:** Zero-shot probabilistic price projections using BigQuery `AI.FORECAST` (`TimesFM`) with 95% upper/lower prediction confidence bands across all Nifty 50 constituents.
- 📊 **Technical & Fundamental Analytics:** Automated calculation of RSI-14, MACD (12/26/9), SMA (20/50/200), EMA (12/26), Bollinger Bands, ATR-14, and key valuation ratios (P/E, P/B, ROE, Debt/Equity, 52-week range) from NSE (`.NS`) market feeds.
- 📰 **Real-Time Sentiment & Market Mood:** Aggregates financial news headlines, macro triggers (RBI policy, FII/DII flows, quarterly earnings), and sector momentum into calibrated polarity scores (`-1.0` to `+1.0`).
- 🎯 **Explainable Recommendations:** Synthesizes technical, forecast, sentiment, and fundamental signals into structured ratings (`STRONG_BUY`, `BUY`, `HOLD`, `SELL`, `STRONG_SELL`) with confidence scores, key catalysts, and risk factors.
- 💬 **Interactive Trading Terminal UI:** Dark-first React 18 dashboard powered by Vite, Tailwind CSS, Recharts confidence fans, TanStack React Query caching, and live `/ws/agent` conversational streaming.
- 🔭 **Production Observability & IaC:** Instrumented with OpenTelemetry exporting traces and structured logs to Google Cloud Trace and Cloud Logging, provisioned reproducibly with Terraform on Cloud Run (`asia-south1`).

---

## Architecture Overview

NiftyAI separates interactive UI rendering, stateless/WebSocket API orchestration, multi-agent reasoning, and warehouse-scale time-series forecasting into cleanly decoupled tiers:

```mermaid
flowchart LR
    User["Trader / Analyst"] -->|"HTTPS / WSS"| FE["React Frontend (Vite + Tailwind + Recharts)"]
    FE -->|"/api/* & /ws/agent"| API["FastAPI Backend (Uvicorn)"]
    API -->|"Routes Queries & Sessions"| Orch["ADK Orchestrator Agent"]

    subgraph Agents["Google ADK Multi-Agent Layer"]
        Orch --> Analysis["Analysis Agent (Technicals & Fundamentals)"]
        Orch --> Forecast["Forecast Agent (TimesFM Querying)"]
        Orch --> Sentiment["Sentiment Agent (News & Mood)"]
        Orch --> Rec["Recommendation Agent (Signal Synthesis)"]
    end

    Analysis -->|"OHLCV & Ratios"| YF["yfinance / NSE Data"]
    Analysis -->|"Historical Series"| BQ[("BigQuery Warehouse")]
    Forecast -->|"AI.FORECAST SQL"| BQML["BigQuery ML (TimesFM)"]
    BQML --> BQ
    Sentiment -->|"Headlines & NLP"| News["Financial News & RSS Feeds"]
    API -.->|"Traces & Logs"| OTel["OpenTelemetry -> Cloud Trace / Logging"]
```

---

## Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | React 18 (`^18.3.1`), Vite 5 (`^5.4.10`), Tailwind CSS 3 (`^3.4.14`) | Responsive dark-mode trading UI (`#030712` palette) and Vite dev proxy |
| **Data Visualization & State** | Recharts (`^2.13.0`), TanStack React Query (`^5.59.0`), Axios (`^1.7.7`), Lucide React | Interactive price/forecast charts, server-state caching, and HTTP/WS clients |
| **Routing & Utilities** | React Router DOM (`^6.28.0`), `date-fns` (`^4.1.0`), `clsx` (`^2.1.1`) | Client-side navigation, IST date formatting, and conditional styling |
| **Backend API** | Python 3.12+, FastAPI, Uvicorn, Pydantic v2 | Async REST endpoints, WebSocket `/ws/agent` streaming, schema validation |
| **AI Agent Framework** | Google Agent Development Kit (`google-adk`), Gemini 2.5 Flash & Pro | Hierarchical tool-calling orchestrator and domain specialist agents |
| **Forecasting & Warehouse** | Google BigQuery, BigQuery ML (`AI.FORECAST` / TimesFM) | Long-horizon OHLCV storage and zero-shot 12-week probabilistic forecasting |
| **Market & News Ingestion** | `yfinance` (NSE `.NS` tickers), `pandas`, `pandas-ta`, News/RSS feeds | Daily/historical OHLCV, technical indicators, fundamentals, and news headlines |
| **Observability** | OpenTelemetry SDK, Cloud Trace, Cloud Logging | End-to-end latency tracing across FastAPI, ADK agents, and BigQuery |
| **Infrastructure** | Docker, Terraform, Cloud Run, Cloud Run Jobs, Cloud Scheduler | Serverless container deployment and daily post-market EOD data ingestion |

---

## Quick Start

### Prerequisites

- **Python** `3.12+` (`pip` or `uv`)
- **Node.js** `20+` and `npm`
- **Google Cloud SDK (`gcloud`)** and a GCP project with BigQuery and Vertex AI / Gemini API enabled
- Optional: **Docker** and **Terraform `1.7+`** for containerized or cloud deployment

### 1. Clone the Repository

```bash
git clone https://github.com/your-org/niftyai.git
cd "Trading App"
```

### 2. Configure Environment Variables

Copy the example environment file and populate your GCP credentials and project ID:

```bash
cp .env.example .env
```

> [!IMPORTANT]
> Make sure `GCP_PROJECT_ID` is set and either `GOOGLE_APPLICATION_CREDENTIALS` (for Vertex AI & BigQuery) or `GOOGLE_API_KEY` (for Gemini Developer API) is configured before starting the backend.

### 3. Setup & Run Backend

```bash
cd backend
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Verify the backend health endpoint at `http://localhost:8000/health` and interactive OpenAPI docs at `http://localhost:8000/docs`.

### 4. Load Initial Nifty 50 Data (First-Time Setup)

```bash
cd backend
python scripts/load_initial_data.py --years 5
```

### 5. Setup & Run Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser. Vite automatically proxies `/api/*` requests to `http://localhost:8000` and `/ws/*` WebSocket connections to `ws://localhost:8000` (configured in `frontend/vite.config.js`).

---

## Environment Variables

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `APP_ENV` | No | `development` | Runtime environment (`development`, `staging`, `production`) |
| `LOG_LEVEL` | No | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `BACKEND_HOST` | No | `0.0.0.0` | Bind address for Uvicorn FastAPI server |
| `BACKEND_PORT` | No | `8000` | Port exposed by FastAPI backend |
| `CORS_ORIGINS` | No | `http://localhost:5173,http://localhost:4173` | Comma-separated allowed CORS origins |
| `GCP_PROJECT_ID` | **Yes** | — | Google Cloud Project ID hosting BigQuery & Vertex AI |
| `GCP_REGION` | No | `asia-south1` | Primary GCP region (Mumbai) for Cloud Run & BigQuery |
| `GOOGLE_APPLICATION_CREDENTIALS` | Conditional | — | Path to GCP service account JSON key (required locally) |
| `BQ_DATASET` | No | `niftyai_market_data` | BigQuery dataset storing prices, fundamentals, forecasts, sentiment |
| `BQ_PRICES_TABLE` | No | `nifty50_daily_prices` | BigQuery table for NSE daily OHLCV history |
| `BQ_FUNDAMENTALS_TABLE` | No | `nifty50_fundamentals` | BigQuery table for stock fundamentals snapshot |
| `BQ_FORECASTS_TABLE` | No | `nifty50_forecasts` | BigQuery table caching 12-week TimesFM projections |
| `BQ_SENTIMENT_TABLE` | No | `nifty50_sentiment` | BigQuery table for aggregated news sentiment scores |
| `GOOGLE_GENAI_USE_VERTEXAI` | No | `TRUE` | Set `TRUE` to route Gemini calls through Vertex AI; `FALSE` for AI Studio |
| `GOOGLE_API_KEY` | Conditional | — | Gemini API key (required when `GOOGLE_GENAI_USE_VERTEXAI=FALSE`) |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Default LLM for Orchestrator, Analysis, Forecast, and Sentiment agents |
| `GEMINI_SYNTHESIS_MODEL` | No | `gemini-2.5-pro` | Reasoning model for final Recommendation synthesis |
| `TIMESFM_HORIZON_WEEKS` | No | `12` | Forecast horizon in weeks passed to BigQuery `AI.FORECAST` |
| `NEWS_API_KEY` | No | — | Optional external news API key supplementing financial RSS feeds |
| `OTEL_ENABLED` | No | `false` | Enable OpenTelemetry exporter to Cloud Trace & Cloud Logging |
| `OTEL_SERVICE_NAME` | No | `niftyai-backend` | OpenTelemetry service identifier |
| `VITE_API_BASE_URL` | No | `""` (proxied `/api`) | Optional frontend API origin override when not using Vite proxy |
| `VITE_WS_URL` | No | `ws://localhost:8000/ws/agent` | WebSocket URL override for agent streaming in production builds |

---

## Project Structure

```text
Trading App/
├── backend/
│   ├── app/
│   │   ├── main.py                      # FastAPI app factory, middleware, OpenTelemetry init
│   │   ├── config.py                    # Typed Pydantic settings
│   │   ├── api/
│   │   │   ├── dependencies.py          # Shared DI (BigQuery, ADK session runner)
│   │   │   └── routes/
│   │   │       ├── health.py            # /health readiness & liveness
│   │   │       ├── stocks.py            # /api/stocks/* market & technical endpoints
│   │   │       ├── forecasts.py         # /api/forecasts/* TimesFM endpoints
│   │   │       ├── sentiment.py         # /api/sentiment/* news & mood endpoints
│   │   │       ├── recommendations.py   # /api/recommendations/* signal endpoints
│   │   │       └── chat.py              # /api/chat & WS /ws/agent
│   │   ├── agents/
│   │   │   ├── orchestrator.py          # Root ADK Orchestrator agent
│   │   │   ├── analysis_agent.py        # Technical & fundamental specialist
│   │   │   ├── forecast_agent.py        # BigQuery ML TimesFM specialist
│   │   │   ├── sentiment_agent.py       # News & market mood specialist
│   │   │   ├── recommendation_agent.py  # Final BUY/HOLD/SELL synthesizer
│   │   │   └── tools/                   # Deterministic market, TA, BQML & news tools
│   │   ├── models/
│   │   │   └── schemas.py               # Pydantic v2 API & WebSocket schemas
│   │   └── services/
│   │       ├── bigquery_service.py      # BigQuery client & query execution
│   │       ├── ingestion_service.py     # yfinance NSE OHLCV & fundamentals ingestion
│   │       ├── forecast_service.py      # AI.FORECAST query runner & cache
│   │       └── telemetry.py             # OpenTelemetry + Cloud Trace/Logging wiring
│   ├── scripts/
│   │   ├── setup_bigquery.sql           # DDL for BigQuery tables & views
│   │   ├── load_initial_data.py         # 5-year Nifty 50 historical backfill
│   │   └── run_daily_ingestion.py       # Post-market EOD batch job
│   ├── tests/                           # Unit & integration test suite
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/
│   ├── index.html                       # Dark-mode root shell
│   ├── package.json                     # React 18, Vite 5, Recharts, TanStack Query
│   ├── postcss.config.js                # PostCSS configuration
│   ├── tailwind.config.js               # Custom dark trading theme tokens
│   ├── vite.config.js                   # Dev/preview server + /api & /ws proxies
│   ├── Dockerfile
│   └── src/
│       ├── main.jsx
│       ├── App.jsx
│       ├── api/                         # Axios client, React Query hooks & WS hook
│       ├── components/                  # Charts, Technicals, Sentiment, AgentChat
│       └── pages/                       # Dashboard, StockDetail, MarketOverview
├── terraform/
│   ├── main.tf                          # Cloud Run, BigQuery, Cloud Scheduler, Jobs
│   ├── iam.tf                           # Service accounts & least-privilege IAM
│   ├── variables.tf
│   ├── outputs.tf
│   └── terraform.tfvars.example
├── docs/
│   ├── ARCHITECTURE.md                  # System, data flow, BQML & observability specs
│   ├── API.md                           # Full REST & WebSocket API specification
│   ├── SETUP.md                         # Local setup, GCP & Terraform deployment guide
│   └── AGENTS.md                        # ADK agent hierarchy, prompts & extensions
├── .env.example
├── docker-compose.yml
└── README.md
```

---

## API Endpoints Summary

Base URL: `http://localhost:8000` (see [API Documentation](docs/API.md) for complete schemas, query parameters, and error formats).

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service liveness and BigQuery/ADK dependency readiness check |
| `GET` | `/api/stocks` | List Nifty 50 constituents with latest price, daily change %, and signal |
| `GET` | `/api/stocks/{symbol}` | Detailed stock quote, sector metadata, and fundamental ratios |
| `GET` | `/api/stocks/{symbol}/history` | Historical OHLCV series for charting (`period`, `interval`) |
| `GET` | `/api/stocks/{symbol}/technicals` | Computed technical indicators (RSI, MACD, SMAs, Bollinger Bands, ATR) |
| `GET` | `/api/forecasts/{symbol}` | 12-week BigQuery ML TimesFM forecast with 95% confidence bounds |
| `POST` | `/api/forecasts/{symbol}/refresh` | Trigger fresh `AI.FORECAST` computation and update cache |
| `GET` | `/api/sentiment/{symbol}` | Stock-specific news headlines, catalysts, and sentiment polarity |
| `GET` | `/api/sentiment/market` | Aggregate Nifty 50 market mood, breadth, and sector sentiment |
| `GET` | `/api/recommendations/{symbol}` | Multi-agent synthesized BUY/HOLD/SELL rating, targets, and thesis |
| `GET` | `/api/recommendations` | Ranked screener of latest Nifty 50 recommendations |
| `POST` | `/api/chat` | Synchronous single-turn query to the ADK Orchestrator agent |
| `WS` | `/ws/agent` | Real-time bidirectional WebSocket streaming with the ADK Orchestrator |

---

## Screenshots

> [!TIP]
> Add captured UI screenshots under `docs/images/` once running locally and update the paths below.

| View | Preview |
| :--- | :--- |
| **Nifty 50 Intelligence Dashboard** | `![NiftyAI Dashboard](docs/images/dashboard-placeholder.png)` *(Placeholder: Market overview, top movers, AI signal screener)* |
| **Stock Detail & 12-Week TimesFM Forecast** | `![Stock Detail Forecast](docs/images/stock-forecast-placeholder.png)` *(Placeholder: Candlestick/line chart with 95% TimesFM confidence fan and RSI/MACD)* |
| **Interactive ADK Agent Terminal** | `![Agent Chat](docs/images/agent-chat-placeholder.png)` *(Placeholder: Real-time `/ws/agent` multi-agent breakdown for RELIANCE.NS)* |

---

## Deployment to GCP

NiftyAI is architected for serverless deployment on **Google Cloud Platform** (`asia-south1`, Mumbai) using **Terraform**:

- **Cloud Run Services:** Hosts both the FastAPI backend (with WebSocket support and session affinity) and the Nginx-served React frontend.
- **BigQuery & BigQuery ML:** Stores partitioned Nifty 50 historical OHLCV tables and executes `AI.FORECAST` TimesFM predictions without managing GPU clusters.
- **Cloud Run Jobs & Cloud Scheduler:** Triggers `run_daily_ingestion.py` every trading weekday at `16:00 IST` (after the 15:30 IST NSE market close) to fetch EOD prices and refresh forecasts.
- **Secret Manager & Cloud IAM:** Secures API keys and enforces least-privilege workload identities.
- **Cloud Trace & Cloud Logging:** Automatically ingests OpenTelemetry spans from FastAPI, ADK agent handoffs, and BigQuery queries.

To provision and deploy:

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your GCP project_id and container image tags
terraform init
terraform plan
terraform apply
```

Follow the complete cloud deployment walkthrough in [Setup & Deployment Guide](docs/SETUP.md).

---

## Documentation Index

- 🏛️ [System Architecture](docs/ARCHITECTURE.md) — End-to-end topology, data flow sequence, BigQuery ML pipeline, OpenTelemetry stack, and architectural rationale
- 📡 [API Reference](docs/API.md) — Detailed REST endpoint contracts, JSON examples, `/ws/agent` WebSocket protocol, and standardized error payloads
- 🛠️ [Setup & Deployment Guide](docs/SETUP.md) — Local environment setup, GCP provisioning, BigQuery ingestion, Terraform deployment, and troubleshooting
- 🤖 [ADK Agent Documentation](docs/AGENTS.md) — Orchestrator and specialist agent designs, tool contracts, sample transcripts, and customization guide

---

## Disclaimer

> [!CAUTION]
> **Not Financial Advice:** NiftyAI is built strictly for **educational, research, and informational purposes**. AI-generated technical summaries, TimesFM probabilistic forecasts, sentiment scores, and BUY/HOLD/SELL ratings do **not** constitute investment advice, portfolio management, or a recommendation to buy or sell any securities under SEBI (Investment Advisers) Regulations or any other jurisdiction. Stock markets involve substantial risk of loss. Always conduct independent due diligence and consult a SEBI-registered financial advisor before making investment decisions.

---

## License

This project is licensed under the **MIT License**.

```text
MIT License

Copyright (c) 2026 NiftyAI Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
