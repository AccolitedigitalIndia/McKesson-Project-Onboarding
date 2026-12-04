output "environment" {
  description = "Short environment name."
  value       = module.conventions.environment
}

output "location" {
  description = "Azure region."
  value       = var.location
}

output "names" {
  description = "Resource names for this environment."
  value       = module.conventions.names
}

output "tags" {
  description = "Standard tags for this environment."
  value       = module.conventions.tags
}

# For the Helm values and the apps' settings.

output "postgresql_fqdn" {
  description = "PostgreSQL host name for DATABASE_URL (resolves privately inside the VNet)."
  value       = module.postgresql.fqdn
}

output "storage_archive_blob_endpoint" {
  description = "Blob endpoint of the storage account (e.g. OKTA_ARCHIVE_ACCOUNT_URL)."
  value       = module.storage_archive.blob_endpoint
}

output "email_sender_domain" {
  description = "Azure-managed sender domain for ACS email (null when email is off)."
  value       = module.communication.sender_domain
}
