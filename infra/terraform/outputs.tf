# ==============================================================================
# NiftyAI - Terraform Outputs
# ==============================================================================

output "frontend_url" {
  description = "Public HTTPS URL of the NiftyAI frontend Cloud Run service."
  value       = google_cloud_run_v2_service.frontend.uri
}

output "backend_url" {
  description = "HTTPS URL of the NiftyAI backend FastAPI Cloud Run service."
  value       = google_cloud_run_v2_service.backend.uri
}

output "bigquery_dataset_id" {
  description = "BigQuery dataset ID storing Nifty 50 prices, fundamentals, sentiment, and forecasts."
  value       = google_bigquery_dataset.niftyai.dataset_id
}

output "bigquery_dataset_full_id" {
  description = "Fully qualified BigQuery dataset resource ID (project:dataset)."
  value       = google_bigquery_dataset.niftyai.id
}

output "artifact_registry_url" {
  description = "Artifact Registry Docker repository base URL."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.niftyai.repository_id}"
}

output "service_account_email" {
  description = "Email address of the dedicated NiftyAI GCP service account."
  value       = google_service_account.app.email
}

output "scheduler_job_name" {
  description = "Name of the Cloud Scheduler job running daily at 4:00 PM IST."
  value       = google_cloud_scheduler_job.daily_batch.name
}
