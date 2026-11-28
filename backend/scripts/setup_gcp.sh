#!/usr/bin/env bash
# ==============================================================================
# NiftyAI - Google Cloud Platform Bootstrap & Deployment Script
# ==============================================================================
# Enables required GCP APIs, creates the application service account, assigns
# least-privilege IAM roles, creates the BigQuery dataset and tables/views,
# creates an Artifact Registry repository, and triggers Cloud Build deployment.
#
# Usage:
#   export PROJECT_ID="your-gcp-project-id"
#   ./backend/scripts/setup_gcp.sh
#
# Optional environment overrides:
#   REGION=asia-south1 ENVIRONMENT=prod BQ_DATASET=niftyai AR_REPO=niftyai \
#   SKIP_BUILD=false ./backend/scripts/setup_gcp.sh
# ==============================================================================

set -euo pipefail

# ------------------------------------------------------------------------------
# Configuration & Defaults
# ------------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
REGION="${REGION:-asia-south1}"
ENVIRONMENT="${ENVIRONMENT:-prod}"
APP_NAME="${APP_NAME:-niftyai}"
AR_REPO="${AR_REPO:-niftyai}"
BQ_DATASET="${BQ_DATASET:-niftyai}"
SA_NAME="${SA_NAME:-${APP_NAME}-${ENVIRONMENT}-app}"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
SKIP_BUILD="${SKIP_BUILD:-false}"
ALLOW_UNAUTH_BACKEND="${ALLOW_UNAUTH_BACKEND:-false}"

if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "ERROR: PROJECT_ID is not set. Export PROJECT_ID=<your-gcp-project-id> or run 'gcloud config set project <id>'." >&2
  exit 1
fi

for cmd in gcloud bq; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Required CLI tool '${cmd}' is not installed or not in PATH." >&2
    exit 1
  fi
done

echo "=============================================================================="
echo "NiftyAI GCP Setup"
echo "  Project ID          : ${PROJECT_ID}"
echo "  Region              : ${REGION}"
echo "  Environment         : ${ENVIRONMENT}"
echo "  Service Account     : ${SA_EMAIL}"
echo "  Artifact Registry   : ${AR_REPO}"
echo "  BigQuery Dataset    : ${BQ_DATASET}"
echo "=============================================================================="

gcloud config set project "${PROJECT_ID}" --quiet

# ------------------------------------------------------------------------------
# 1. Enable Required Google Cloud APIs
# ------------------------------------------------------------------------------
echo "[1/6] Enabling required GCP APIs..."
REQUIRED_APIS=(
  "bigquery.googleapis.com"
  "run.googleapis.com"
  "cloudbuild.googleapis.com"
  "artifactregistry.googleapis.com"
  "cloudscheduler.googleapis.com"
  "logging.googleapis.com"
  "monitoring.googleapis.com"
  "iam.googleapis.com"
)

gcloud services enable "${REQUIRED_APIS[@]}" \
  --project="${PROJECT_ID}" \
  --quiet

# ------------------------------------------------------------------------------
# 2. Create Dedicated Application Service Account
# ------------------------------------------------------------------------------
echo "[2/6] Creating service account ${SA_EMAIL} (if absent)..."
if gcloud iam service-accounts describe "${SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  echo "  Service account already exists: ${SA_EMAIL}"
else
  gcloud iam service-accounts create "${SA_NAME}" \
    --project="${PROJECT_ID}" \
    --display-name="NiftyAI Application Service Account (${ENVIRONMENT})" \
    --description="Runtime identity for NiftyAI Cloud Run, BigQuery, and Cloud Scheduler" \
    --quiet
fi

# ------------------------------------------------------------------------------
# 3. Grant Project IAM Roles
# ------------------------------------------------------------------------------
echo "[3/6] Granting IAM roles to ${SA_EMAIL}..."
IAM_ROLES=(
  "roles/bigquery.dataEditor"
  "roles/bigquery.jobUser"
  "roles/run.invoker"
  "roles/logging.logWriter"
  "roles/monitoring.metricWriter"
)

for role in "${IAM_ROLES[@]}"; do
  echo "  Binding ${role}..."
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="${role}" \
    --condition=None \
    --quiet >/dev/null
done

# ------------------------------------------------------------------------------
# 4. Create Artifact Registry Docker Repository
# ------------------------------------------------------------------------------
echo "[4/6] Ensuring Artifact Registry repository '${AR_REPO}' in ${REGION}..."
if gcloud artifacts repositories describe "${AR_REPO}" \
  --project="${PROJECT_ID}" \
  --location="${REGION}" >/dev/null 2>&1; then
  echo "  Artifact Registry repository already exists: ${AR_REPO}"
else
  gcloud artifacts repositories create "${AR_REPO}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --repository-format=docker \
    --description="NiftyAI backend and frontend Docker images" \
    --quiet
fi

# ------------------------------------------------------------------------------
# 5. Create BigQuery Dataset & Apply Schema DDL
# ------------------------------------------------------------------------------
echo "[5/6] Ensuring BigQuery dataset '${BQ_DATASET}' in ${REGION}..."
if bq --project_id="${PROJECT_ID}" show --dataset "${PROJECT_ID}:${BQ_DATASET}" >/dev/null 2>&1; then
  echo "  BigQuery dataset already exists: ${PROJECT_ID}:${BQ_DATASET}"
else
  bq --project_id="${PROJECT_ID}" --location="${REGION}" mk \
    --dataset \
    --description="NiftyAI NSE Nifty 50 prices, fundamentals, sentiment, and ML forecasts" \
    "${PROJECT_ID}:${BQ_DATASET}"
fi

SETUP_SQL="${REPO_ROOT}/infra/bigquery/setup.sql"
if [[ -f "${SETUP_SQL}" ]]; then
  echo "  Applying BigQuery DDL from ${SETUP_SQL}..."
  if [[ "${BQ_DATASET}" == "niftyai" ]]; then
    bq --project_id="${PROJECT_ID}" --location="${REGION}" query \
      --use_legacy_sql=false < "${SETUP_SQL}"
  else
    sed "s/\bniftyai\b/${BQ_DATASET}/g" "${SETUP_SQL}" | \
      bq --project_id="${PROJECT_ID}" --location="${REGION}" query \
        --use_legacy_sql=false
  fi
else
  echo "  WARNING: ${SETUP_SQL} not found; skipping table/view DDL." >&2
fi

# ------------------------------------------------------------------------------
# 6. Build and Deploy via Cloud Build -> Cloud Run
# ------------------------------------------------------------------------------
if [[ "${SKIP_BUILD}" == "true" ]]; then
  echo "[6/6] SKIP_BUILD=true; skipping Cloud Build and Cloud Run deployment."
else
  echo "[6/6] Submitting build & Cloud Run deployment via Cloud Build..."
  BACKEND_AUTH_FLAG="--no-allow-unauthenticated"
  if [[ "${ALLOW_UNAUTH_BACKEND}" == "true" ]]; then
    BACKEND_AUTH_FLAG="--allow-unauthenticated"
  fi

  gcloud builds submit "${REPO_ROOT}" \
    --project="${PROJECT_ID}" \
    --config="${REPO_ROOT}/infra/cloudbuild.yaml" \
    --substitutions="_REGION=${REGION},_AR_REPO=${AR_REPO},_BACKEND_SERVICE=${APP_NAME}-${ENVIRONMENT}-backend,_FRONTEND_SERVICE=${APP_NAME}-${ENVIRONMENT}-frontend,_SERVICE_ACCOUNT=${SA_NAME},_BQ_DATASET=${BQ_DATASET},_ENVIRONMENT=${ENVIRONMENT},_BACKEND_AUTH_FLAG=${BACKEND_AUTH_FLAG}"

  FRONTEND_URL="$(gcloud run services describe "${APP_NAME}-${ENVIRONMENT}-frontend" \
    --project="${PROJECT_ID}" \
    --region="${REGION}" \
    --format='value(status.url)' 2>/dev/null || true)"
  BACKEND_URL="$(gcloud run services describe "${APP_NAME}-${ENVIRONMENT}-backend" \
    --project="${PROJECT_ID}" \
    --region="${REGION}" \
    --format='value(status.url)' 2>/dev/null || true)"

  echo ""
  echo "Deployment complete!"
  echo "  Backend URL  : ${BACKEND_URL:-<unavailable>}"
  echo "  Frontend URL : ${FRONTEND_URL:-<unavailable>}"
fi

echo "Done."
