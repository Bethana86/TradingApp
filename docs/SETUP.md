# NiftyAI Setup & Deployment Guide

Step-by-step instructions to configure local development, provision Google Cloud resources, load historical Nifty 50 data into BigQuery, automate daily post-market ingestion, deploy with Terraform, and enable OpenTelemetry observability.

---

## 1. Prerequisites

Ensure the following tools are installed and available on your `PATH`:

| Tool | Minimum Version | Verification Command | Purpose |
| :--- | :--- | :--- | :--- |
| **Python** | `3.12+` | `python --version` | FastAPI backend, ADK agents, ingestion scripts |
| **Node.js & npm** | `20+` | `node --version && npm --version` | React 18 + Vite 5 frontend build & dev server |
| **Google Cloud CLI** | Latest | `gcloud --version` | GCP project setup, Auth ADC, Artifact Registry, Cloud Run |
| **Google Cloud Account** | Active Billing | `gcloud auth list` | BigQuery ML (`AI.FORECAST`), Vertex AI Gemini, Cloud Run |
| **Terraform** *(for cloud deploy)* | `1.7+` | `terraform --version` | Infrastructure as Code provisioning |
| **Docker** *(optional)* | `24+` | `docker --version` | Building container images & running `docker-compose` |

---

## 2. Local Development Setup

### 2.1 Clone the Repository

```bash
git clone https://github.com/your-org/niftyai.git
cd "Trading App"
```

### 2.2 Backend Python Environment

Create an isolated virtual environment inside `backend/` and install dependencies:

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**macOS / Linux (Bash/Zsh):**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 2.3 Frontend Node.js Setup

Install the React, Vite, Tailwind CSS, Recharts, and TanStack Query dependencies defined in `frontend/package.json`:

```bash
cd frontend
npm install
```

---

## 3. GCP Project Setup

NiftyAI relies on **BigQuery** (warehouse + TimesFM forecasting via `AI.FORECAST`) and **Vertex AI / Gemini** (for Google ADK agents). Deploy in **`asia-south1` (Mumbai)** for minimal latency to Indian market users.

### 3.1 Authenticate and Select Project

```bash
gcloud auth login
gcloud auth application-default login

export GCP_PROJECT_ID="your-niftyai-project-id"
export GCP_REGION="asia-south1"

gcloud config set project "$GCP_PROJECT_ID"
gcloud config set compute/region "$GCP_REGION"
```

> [!NOTE]
> Verify billing is linked to `$GCP_PROJECT_ID` in the Google Cloud Console (`Billing -> Link a billing account`), as BigQuery ML and Vertex AI require an active billing account.

### 3.2 Enable Required GCP APIs

```bash
gcloud services enable \
  bigquery.googleapis.com \
  bigqueryconnection.googleapis.com \
  aiplatform.googleapis.com \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  cloudscheduler.googleapis.com \
  secretmanager.googleapis.com \
  cloudtrace.googleapis.com \
  logging.googleapis.com \
  monitoring.googleapis.com
```

### 3.3 Create a Service Account for Local Development

For local runs (when not using personal ADC credentials), create a dedicated service account with least-privilege permissions:

```bash
gcloud iam service-accounts create niftyai-local-dev \
  --display-name="NiftyAI Local Development SA"

SA_EMAIL="niftyai-local-dev@${GCP_PROJECT_ID}.iam.gserviceaccount.com"

# Grant BigQuery Data Editor + Job User (required for AI.FORECAST queries)
gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/bigquery.dataEditor"

gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/bigquery.jobUser"

# Grant Vertex AI User for Gemini models
gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/aiplatform.user"

# Grant Cloud Trace & Logging write permissions for OpenTelemetry testing
gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/cloudtrace.agent"

gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/logging.logWriter"

# Download JSON key locally (keep outside git!)
mkdir -p ~/.secrets
gcloud iam service-accounts keys create ~/.secrets/niftyai-dev-sa.json \
  --iam-account="$SA_EMAIL"
```

> [!CAUTION]
> Never commit service account JSON files or `.env` files to version control. Add `*.json` credential files and `.env` to `.gitignore`.

### 3.4 Initialize BigQuery Dataset & Tables

Create the `niftyai_market_data` dataset in `asia-south1` and initialize the partitioned OHLCV, fundamentals, forecasts, and sentiment tables:

```bash
bq --location="$GCP_REGION" mk --dataset \
  --description="NiftyAI NSE Nifty 50 market data, forecasts, and sentiment" \
  "${GCP_PROJECT_ID}:niftyai_market_data"
```

Run `backend/scripts/setup_bigquery.sql` (replacing `${GCP_PROJECT_ID}` or executing via `bq query`):

```sql
CREATE TABLE IF NOT EXISTS `niftyai_market_data.nifty50_daily_prices` (
  symbol STRING NOT NULL,
  trade_date DATE NOT NULL,
  open FLOAT64,
  high FLOAT64,
  low FLOAT64,
  close FLOAT64,
  adj_close FLOAT64,
  volume INT64,
  ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP()
)
PARTITION BY trade_date
CLUSTER BY symbol;

CREATE TABLE IF NOT EXISTS `niftyai_market_data.nifty50_fundamentals` (
  symbol STRING NOT NULL,
  company_name STRING,
  sector STRING,
  industry STRING,
  market_cap_cr FLOAT64,
  pe_ratio FLOAT64,
  pb_ratio FLOAT64,
  roe_pct FLOAT64,
  debt_to_equity FLOAT64,
  dividend_yield_pct FLOAT64,
  eps_ttm FLOAT64,
  beta FLOAT64,
  week_52_high FLOAT64,
  week_52_low FLOAT64,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP()
);

CREATE TABLE IF NOT EXISTS `niftyai_market_data.nifty50_forecasts` (
  symbol STRING NOT NULL,
  generated_at TIMESTAMP NOT NULL,
  forecast_date DATE NOT NULL,
  horizon_week INT64 NOT NULL,
  predicted_close FLOAT64 NOT NULL,
  lower_bound_95 FLOAT64,
  upper_bound_95 FLOAT64,
  confidence_level FLOAT64,
  model_name STRING
)
PARTITION BY DATE(generated_at)
CLUSTER BY symbol;

CREATE TABLE IF NOT EXISTS `niftyai_market_data.nifty50_sentiment` (
  symbol STRING NOT NULL,
  analyzed_at TIMESTAMP NOT NULL,
  window_days INT64,
  sentiment_score FLOAT64,
  mood STRING,
  article_count INT64,
  catalysts ARRAY<STRING>,
  headlines_json STRING
)
PARTITION BY DATE(analyzed_at)
CLUSTER BY symbol;
```

---

## 4. Environment Configuration

Copy `.env.example` to `.env` in the workspace root and configure it:

```ini
# Application
APP_ENV=development
LOG_LEVEL=INFO
BACKEND_HOST=0.0.0.0
BACKEND_PORT=8000
CORS_ORIGINS=http://localhost:5173,http://localhost:4173

# Google Cloud Platform
GCP_PROJECT_ID=your-niftyai-project-id
GCP_REGION=asia-south1
GOOGLE_APPLICATION_CREDENTIALS=/path/to/.secrets/niftyai-dev-sa.json

# BigQuery Schema
BQ_DATASET=niftyai_market_data
BQ_PRICES_TABLE=nifty50_daily_prices
BQ_FUNDAMENTALS_TABLE=nifty50_fundamentals
BQ_FORECASTS_TABLE=nifty50_forecasts
BQ_SENTIMENT_TABLE=nifty50_sentiment

# Google ADK & Gemini Models
GOOGLE_GENAI_USE_VERTEXAI=TRUE
# Required only if GOOGLE_GENAI_USE_VERTEXAI=FALSE:
# GOOGLE_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-2.5-flash
GEMINI_SYNTHESIS_MODEL=gemini-2.5-pro

# Forecasting & News
TIMESFM_HORIZON_WEEKS=12
NEWS_API_KEY=

# Observability (OpenTelemetry)
OTEL_ENABLED=false
OTEL_SERVICE_NAME=niftyai-backend

# Frontend Overrides (Optional; Vite proxies /api and /ws in dev)
VITE_API_BASE_URL=
VITE_WS_URL=ws://localhost:8000/ws/agent
```

> [!TIP]
> If you prefer authenticating with Gemini AI Studio instead of Vertex AI during local prototyping, set `GOOGLE_GENAI_USE_VERTEXAI=FALSE` and supply `GOOGLE_API_KEY`. BigQuery still uses `GOOGLE_APPLICATION_CREDENTIALS` or `gcloud auth application-default login`.

---

## 5. Running Locally

Start the FastAPI backend and Vite frontend in separate terminals:

### Terminal 1 — Start FastAPI Backend (`http://localhost:8000`)

```bash
cd backend
# Activate .venv first
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Confirm startup:
```bash
curl http://localhost:8000/health
```

### Terminal 2 — Start React Frontend (`http://localhost:5173`)

```bash
cd frontend
npm run dev
```

Navigate to **`http://localhost:5173`**. As configured in `frontend/vite.config.js`:
- All requests to `/api/*` are proxied to `http://localhost:8000`.
- All WebSocket connections to `/ws/*` (including `/ws/agent`) are proxied to `ws://localhost:8000`.

### Optional — Test Production Preview Build Locally

```bash
cd frontend
npm run build
npm run preview
```

This serves the production bundle on `http://localhost:4173` with the same `/api` and `/ws` proxy rules.

---

## 6. Initial Data Load

Before querying forecasts or technical history, backfill 5 years of historical NSE Nifty 50 OHLCV data and fundamental snapshots into BigQuery:

```bash
cd backend
python scripts/load_initial_data.py --years 5 --generate-forecasts
```

### What the Script Does
1. Iterates through all 50 Nifty 50 tickers (`RELIANCE.NS`, `TCS.NS`, ..., plus `^NSEI`).
2. Fetches 5 years of adjusted daily OHLCV bars and fundamental ratios from `yfinance` with polite rate-limiting retries.
3. Upserts rows into `nifty50_daily_prices` and `nifty50_fundamentals`.
4. Optionally triggers initial 12-week `AI.FORECAST` (`TimesFM`) runs to pre-populate `nifty50_forecasts`.

### Verify Data Load in BigQuery

```bash
bq query --use_legacy_sql=false "
SELECT
  COUNT(DISTINCT symbol) AS symbol_count,
  COUNT(*) AS total_rows,
  MIN(trade_date) AS earliest_date,
  MAX(trade_date) AS latest_date
FROM \`${GCP_PROJECT_ID}.niftyai_market_data.nifty50_daily_prices\`
"
```

Expected output: `50`–`51` symbols (50 equities + optional `^NSEI`) and ~`60,000+` daily price rows.

---

## 7. Setting Up Daily Batch Ingestion

The NSE equity market closes at **`15:30 IST`** (Monday–Friday). Configure daily EOD ingestion at **`16:00 IST`** (allowing 30 minutes for final NSE closing price settlements).

### Option A: Cloud Scheduler + Cloud Run Job (Production GCP)

Terraform provisions this automatically, or you can configure it manually with `gcloud`:

```bash
# Create Cloud Run Job using the backend container image
gcloud run jobs create niftyai-daily-ingestion \
  --image="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/niftyai/backend:latest" \
  --region="$GCP_REGION" \
  --command="python" \
  --args="scripts/run_daily_ingestion.py" \
  --set-env-vars="GCP_PROJECT_ID=${GCP_PROJECT_ID},BQ_DATASET=niftyai_market_data" \
  --task-timeout=900s \
  --max-retries=2

# Schedule Monday–Friday at 16:00 IST
gcloud scheduler jobs create http niftyai-eod-trigger \
  --location="$GCP_REGION" \
  --schedule="0 16 * * 1-5" \
  --time-zone="Asia/Kolkata" \
  --uri="https://${GCP_REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${GCP_PROJECT_ID}/jobs/niftyai-daily-ingestion:run" \
  --http-method=POST \
  --oauth-service-account-email="niftyai-scheduler@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
```

### Option B: Local Cron / Windows Task Scheduler

- **Linux/macOS (`crontab -e`):**
  ```cron
  0 16 * * 1-5 cd /path/to/Trading\ App/backend && .venv/bin/python scripts/run_daily_ingestion.py >> /var/log/niftyai_ingest.log 2>&1
  ```
- **Windows Task Scheduler:** Create a weekday trigger at `16:00` running `C:\path\to\Trading App\backend\.venv\Scripts\python.exe` with argument `scripts\run_daily_ingestion.py` and start-in directory `C:\path\to\Trading App\backend`.

---

## 8. Deploying to GCP with Terraform

### 8.1 Build & Push Container Images

Create an Artifact Registry repository and push both backend and frontend images:

```bash
gcloud artifacts repositories create niftyai \
  --repository-format=docker \
  --location="$GCP_REGION" \
  --description="NiftyAI Docker images"

gcloud auth configure-docker "${GCP_REGION}-docker.pkg.dev"

# Build & push backend
docker build -t "${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/niftyai/backend:v1.0.0" ./backend
docker push "${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/niftyai/backend:v1.0.0"

# Build & push frontend
docker build -t "${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/niftyai/frontend:v1.0.0" ./frontend
docker push "${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/niftyai/frontend:v1.0.0"
```

### 8.2 Configure Terraform Variables

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars`:
```hcl
project_id     = "your-niftyai-project-id"
region         = "asia-south1"
environment    = "production"
backend_image  = "asia-south1-docker.pkg.dev/your-niftyai-project-id/niftyai/backend:v1.0.0"
frontend_image = "asia-south1-docker.pkg.dev/your-niftyai-project-id/niftyai/frontend:v1.0.0"
bq_dataset_id  = "niftyai_market_data"
gemini_model   = "gemini-2.5-flash"
```

### 8.3 Plan & Apply Infrastructure

```bash
terraform init
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

Terraform provisions:
- Cloud Run service for `niftyai-backend` (WebSockets enabled, min-instances configurable, `OTEL_ENABLED=true`)
- Cloud Run service for `niftyai-frontend`
- BigQuery dataset & tables (`nifty50_daily_prices`, `nifty50_fundamentals`, `nifty50_forecasts`, `nifty50_sentiment`)
- Least-privilege Cloud Run runtime & scheduler service accounts (`iam.tf`)
- Cloud Run Job (`niftyai-daily-ingestion`) & Cloud Scheduler weekday EOD trigger (`16:00 Asia/Kolkata`)
- Secret Manager secrets for optional API keys (`NEWS_API_KEY`)

---

## 9. Monitoring and Observability Setup

### 9.1 Enable OpenTelemetry in Production

Set `OTEL_ENABLED=true` and `OTEL_SERVICE_NAME=niftyai-backend` in your Cloud Run service environment (configured by Terraform). At startup, `backend/app/services/telemetry.py`:
1. Initializes `TracerProvider` with `CloudTraceSpanExporter`.
2. Instruments FastAPI routes, outbound HTTPX/requests calls, and BigQuery SQL calls.
3. Attaches `trace_id` and `span_id` to structured JSON logs emitted to stdout so Cloud Logging automatically links logs to Cloud Trace spans.

### 9.2 View Traces & Logs in Cloud Console

- **Cloud Trace:** Inspect latency breakdowns across `/api/recommendations/{symbol}`, ADK `AgentTool` invocations, Gemini LLM latency, and BigQuery `AI.FORECAST` queries.
- **Cloud Logging Queries:**
  - Filter slow agent turns (`> 5s`):
    ```text
    resource.type="cloud_run_revision"
    resource.labels.service_name="niftyai-backend"
    jsonPayload.duration_ms > 5000
    ```
  - Filter daily ingestion job errors:
    ```text
    resource.type="cloud_run_job"
    resource.labels.job_name="niftyai-daily-ingestion"
    severity>=ERROR
    ```

### 9.3 Recommended Alerts & Budget Controls

- **Uptime Check:** Poll `GET https://<backend-url>/health` every 60 seconds.
- **Error Rate Alert:** Trigger notification when `5xx` responses exceed 2% over a 5-minute window.
- **BigQuery Cost Guard:** Set `maximum_bytes_billed` in `bigquery_service.py` and configure a monthly GCP Billing Budget alert.

---

## 10. Troubleshooting Common Issues

| Issue | Likely Cause | Resolution |
| :--- | :--- | :--- |
| **`DefaultCredentialsError: Could not automatically determine credentials`** | Missing ADC or invalid `GOOGLE_APPLICATION_CREDENTIALS` path | Run `gcloud auth application-default login` or verify `GOOGLE_APPLICATION_CREDENTIALS` points to an existing JSON key file. |
| **`403 Access Denied: BigQuery AI.FORECAST / Vertex AI`** | Missing IAM roles or API not enabled | Enable `bigquery.googleapis.com` and `aiplatform.googleapis.com`; assign `roles/bigquery.jobUser`, `roles/bigquery.dataEditor`, and `roles/aiplatform.user`. |
| **`Not found: Table ...` or Dataset location mismatch** | BigQuery dataset created in `US` instead of `asia-south1` | Ensure dataset location matches `GCP_REGION` (`asia-south1`) and `BQ_DATASET` matches `.env`. |
| **`AI.FORECAST` returns sparse or error status** | Too few historical rows (`< 30` weeks) or irregular gaps | Run `load_initial_data.py --years 5` and ensure SQL resamples daily NSE bars into weekly (`WEEK(FRIDAY)`) series before passing to `AI.FORECAST`. |
| **`yfinance` empty dataframe or HTTP 429 rate limit** | Missing `.NS` suffix or burst requests during backfill | Ensure tickers end with `.NS` (e.g., `RELIANCE.NS`) and add backoff/throttling (`--batch-delay 0.5`) during full 50-stock loads. |
| **Frontend `/api` or `/ws/agent` fails with 502/ECONNREFUSED** | Backend not running on port `8000` | Start `uvicorn app.main:app --port 8000` before testing `http://localhost:5173`; verify `frontend/vite.config.js` proxy targets `localhost:8000`. |
| **WebSocket disconnects immediately on Cloud Run** | Request timeout or missing sticky sessions / WS URL | Use `wss://` (HTTPS sites block unencrypted `ws://`) and set Cloud Run request timeout (e.g., `300s`–`3600s`). |
| **`npm install` fails on Windows (`EPERM` / Node version mismatch)** | Outdated Node.js (`< 20`) or locked `node_modules` | Upgrade to Node.js `20+`, close editors locking files, delete `node_modules`, and re-run `npm install`. |
