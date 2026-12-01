output "id" {
  description = "Storage account ID."
  value       = azurerm_storage_account.this.id
}

output "name" {
  description = "Storage account name."
  value       = azurerm_storage_account.this.name
}

output "blob_endpoint" {
  description = "Blob endpoint (e.g. OKTA_ARCHIVE_ACCOUNT_URL for invitation-service)."
  value       = azurerm_storage_account.this.primary_blob_endpoint
}
