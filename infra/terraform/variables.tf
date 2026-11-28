# ==============================================================================
# NiftyAI - Terraform Input Variables
# ==============================================================================

variable "project_id" {
  description = "Google Cloud Project ID where NiftyAI resources will be provisioned."
  type        = string

  validation {
    condition     = length(trimspace(var.project_id)) > 0
    error_message = "project_id must be a non-empty GCP project ID."
  }
}

variable "region" {
  description = "Google Cloud region for Cloud Run, Artifact Registry, BigQuery, and Cloud Scheduler."
  type        = string
  default     = "asia-south1"
}

variable "environment" {
  description = "Deployment environment identifier (dev, staging, or prod)."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "app_name" {
  description = "Base application prefix used for naming GCP resources."
  type        = string
  default     = "niftyai"
}

variable "enable_apis" {
  description = "Whether Terraform should enable required GCP APIs on the project."
  type        = bool
  default     = true
}

variable "artifact_registry_repo" {
  description = "Artifact Registry repository ID for backend and frontend container images."
  type        = string
  default     = "niftyai"
}

variable "bq_dataset_id" {
  description = "BigQuery dataset ID for NiftyAI market data and ML forecasts."
  type        = string
  default     = "niftyai"
}

variable "backend_image" {
  description = "Optional full container image URI for the backend service. Defaults to Artifact Registry latest."
  type        = string
  default     = null
}

variable "frontend_image" {
  description = "Optional full container image URI for the frontend service. Defaults to Artifact Registry latest."
  type        = string
  default     = null
}

variable "backend_cpu" {
  description = "CPU allocation for each backend Cloud Run container instance."
  type        = string
  default     = "1"
}

variable "backend_memory" {
  description = "Memory limit for each backend Cloud Run container instance."
  type        = string
  default     = "1Gi"
}

variable "backend_min_instances" {
  description = "Minimum number of warm backend Cloud Run instances."
  type        = number
  default     = 0
}

variable "backend_max_instances" {
  description = "Maximum number of backend Cloud Run instances for autoscaling."
  type        = number
  default     = 10
}

variable "frontend_cpu" {
  description = "CPU allocation for each frontend Cloud Run container instance."
  type        = string
  default     = "1"
}

variable "frontend_memory" {
  description = "Memory limit for each frontend Cloud Run container instance."
  type        = string
  default     = "512Mi"
}

variable "frontend_min_instances" {
  description = "Minimum number of warm frontend Cloud Run instances."
  type        = number
  default     = 0
}

variable "frontend_max_instances" {
  description = "Maximum number of frontend Cloud Run instances for autoscaling."
  type        = number
  default     = 10
}

variable "batch_schedule" {
  description = "Cron schedule for the daily batch Cloud Scheduler job in Asia/Kolkata timezone (default: daily 4:00 PM IST; use '0 16 * * 1-5' for NSE trading weekdays only)."
  type        = string
  default     = "0 16 * * *"
}

variable "allow_unauthenticated_backend" {
  description = "Grant roles/run.invoker to allUsers on the backend service (enable when frontend Nginx proxies directly to backend without IAM auth)."
  type        = bool
  default     = false
}

variable "deletion_protection" {
  description = "Enable deletion protection on Cloud Run v2 services."
  type        = bool
  default     = false
}
