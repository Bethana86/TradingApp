# ==============================================================================
# NiftyAI - Terraform Google Cloud Infrastructure
# ==============================================================================
# Provisions Artifact Registry, BigQuery dataset (asia-south1), Cloud Run v2
# services (backend & frontend), dedicated service account & IAM bindings,
# and a daily 4:00 PM IST Cloud Scheduler job for Nifty 50 batch updates.
# ==============================================================================

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  name_prefix = "${var.app_name}-${var.environment}"

  common_labels = {
    app         = var.app_name
    environment = var.environment
    managed_by  = "terraform"
  }

  required_apis = var.enable_apis ? toset([
    "artifactregistry.googleapis.com",
    "bigquery.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudscheduler.googleapis.com",
    "iam.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
  ]) : toset([])

  backend_image_uri = coalesce(
    var.backend_image,
    "${var.region}-docker.pkg.dev/${var.project_id}/${var.artifact_registry_repo}/niftyai-backend:latest"
  )

  frontend_image_uri = coalesce(
    var.frontend_image,
    "${var.region}-docker.pkg.dev/${var.project_id}/${var.artifact_registry_repo}/niftyai-frontend:latest"
  )
}

# ------------------------------------------------------------------------------
# Enable Required GCP APIs
# ------------------------------------------------------------------------------
resource "google_project_service" "apis" {
  for_each = local.required_apis

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# ------------------------------------------------------------------------------
# Dedicated Application Service Account
# ------------------------------------------------------------------------------
resource "google_service_account" "app" {
  project      = var.project_id
  account_id   = "${local.name_prefix}-app"
  display_name = "NiftyAI Application Service Account (${var.environment})"
  description  = "Runtime identity for NiftyAI Cloud Run services, BigQuery jobs, and Cloud Scheduler"

  depends_on = [google_project_service.apis]
}

# ------------------------------------------------------------------------------
# Project-Level IAM Bindings (BigQuery, Cloud Run, Logging & Monitoring)
# ------------------------------------------------------------------------------
locals {
  app_iam_roles = toset([
    "roles/bigquery.dataEditor",
    "roles/bigquery.jobUser",
    "roles/run.invoker",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

resource "google_project_iam_member" "app_roles" {
  for_each = local.app_iam_roles

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.app.email}"
}

# ------------------------------------------------------------------------------
# Artifact Registry Docker Repository
# ------------------------------------------------------------------------------
resource "google_artifact_registry_repository" "niftyai" {
  project       = var.project_id
  location      = var.region
  repository_id = var.artifact_registry_repo
  description   = "Docker container images for NiftyAI backend and frontend"
  format        = "DOCKER"
  labels        = local.common_labels

  cleanup_policies {
    id     = "keep-recent-images"
    action = "KEEP"
    most_recent_versions {
      keep_count = 10
    }
  }

  depends_on = [google_project_service.apis]
}

# ------------------------------------------------------------------------------
# BigQuery Dataset (Mumbai - asia-south1)
# ------------------------------------------------------------------------------
resource "google_bigquery_dataset" "niftyai" {
  project                    = var.project_id
  dataset_id                 = var.bq_dataset_id
  friendly_name              = "NiftyAI Market Intelligence (${var.environment})"
  description                = "NSE Nifty 50 OHLCV prices, fundamentals, sentiment scores, and ML forecasts"
  location                   = var.region
  delete_contents_on_destroy = var.environment != "prod"
  labels                     = local.common_labels

  depends_on = [google_project_service.apis]
}

# ------------------------------------------------------------------------------
# Cloud Run v2 Service - FastAPI Backend
# ------------------------------------------------------------------------------
resource "google_cloud_run_v2_service" "backend" {
  project             = var.project_id
  name                = "${local.name_prefix}-backend"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = var.deletion_protection
  labels              = local.common_labels

  template {
    service_account = google_service_account.app.email
    timeout         = "300s"

    scaling {
      min_instance_count = var.backend_min_instances
      max_instance_count = var.backend_max_instances
    }

    containers {
      image = local.backend_image_uri

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = var.backend_cpu
          memory = var.backend_memory
        }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      env {
        name  = "ENVIRONMENT"
        value = var.environment
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "BQ_DATASET"
        value = google_bigquery_dataset.niftyai.dataset_id
      }
      env {
        name  = "BQ_LOCATION"
        value = var.region
      }
      env {
        name  = "LOG_LEVEL"
        value = var.environment == "prod" ? "INFO" : "DEBUG"
      }

      startup_probe {
        initial_delay_seconds = 5
        timeout_seconds       = 5
        period_seconds        = 10
        failure_threshold     = 6

        http_get {
          path = "/health"
          port = 8000
        }
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  depends_on = [
    google_project_service.apis,
    google_project_iam_member.app_roles,
    google_bigquery_dataset.niftyai,
  ]
}

# Grant Cloud Scheduler / internal callers permission to invoke the backend
resource "google_cloud_run_v2_service_iam_member" "backend_app_invoker" {
  project  = google_cloud_run_v2_service.backend.project
  location = google_cloud_run_v2_service.backend.location
  name     = google_cloud_run_v2_service.backend.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.app.email}"
}

# Optional public backend access (set allow_unauthenticated_backend = true if
# Nginx proxies directly to backend without IAM OIDC / API Gateway auth).
resource "google_cloud_run_v2_service_iam_member" "backend_public" {
  count = var.allow_unauthenticated_backend ? 1 : 0

  project  = google_cloud_run_v2_service.backend.project
  location = google_cloud_run_v2_service.backend.location
  name     = google_cloud_run_v2_service.backend.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# ------------------------------------------------------------------------------
# Cloud Run v2 Service - React SPA Frontend (Nginx)
# ------------------------------------------------------------------------------
resource "google_cloud_run_v2_service" "frontend" {
  project             = var.project_id
  name                = "${local.name_prefix}-frontend"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = var.deletion_protection
  labels              = local.common_labels

  template {
    service_account = google_service_account.app.email
    timeout         = "60s"

    scaling {
      min_instance_count = var.frontend_min_instances
      max_instance_count = var.frontend_max_instances
    }

    containers {
      image = local.frontend_image_uri

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = var.frontend_cpu
          memory = var.frontend_memory
        }
        cpu_idle = true
      }

      env {
        name  = "BACKEND_URL"
        value = google_cloud_run_v2_service.backend.uri
      }

      startup_probe {
        initial_delay_seconds = 2
        timeout_seconds       = 3
        period_seconds        = 5
        failure_threshold     = 5

        http_get {
          path = "/nginx-health"
          port = 8080
        }
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  depends_on = [
    google_project_service.apis,
    google_cloud_run_v2_service.backend,
  ]
}

# Allow unauthenticated public access to the frontend Cloud Run v2 service
# (uses google_cloud_run_v2_service_iam_member to match the v2 service API)
resource "google_cloud_run_v2_service_iam_member" "frontend_public" {
  project  = google_cloud_run_v2_service.frontend.project
  location = google_cloud_run_v2_service.frontend.location
  name     = google_cloud_run_v2_service.frontend.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# ------------------------------------------------------------------------------
# Cloud Scheduler Job - Daily 4:00 PM IST EOD Batch Ingestion & ML Refresh
# ------------------------------------------------------------------------------
resource "google_cloud_scheduler_job" "daily_batch" {
  project          = var.project_id
  name             = "${local.name_prefix}-daily-batch"
  region           = var.region
  description      = "Triggers Nifty 50 daily EOD data ingestion and BigQuery ML updates at 4:00 PM IST"
  schedule         = var.batch_schedule
  time_zone        = "Asia/Kolkata"
  attempt_deadline = "320s"

  retry_config {
    retry_count          = 2
    min_backoff_duration = "30s"
    max_backoff_duration = "300s"
  }

  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.backend.uri}/api/v1/batch/daily"
    headers = {
      "Content-Type" = "application/json"
    }
    body = base64encode(jsonencode({
      source      = "cloud-scheduler"
      environment = var.environment
    }))

    oidc_token {
      service_account_email = google_service_account.app.email
      audience              = google_cloud_run_v2_service.backend.uri
    }
  }

  depends_on = [
    google_project_service.apis,
    google_cloud_run_v2_service_iam_member.backend_app_invoker,
  ]
}
