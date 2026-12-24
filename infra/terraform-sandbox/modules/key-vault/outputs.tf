output "id" {
  description = "Key Vault ID."
  value       = azurerm_key_vault.this.id
}

output "name" {
  description = "Key Vault name (the Helm chart's keyVault.name)."
  value       = azurerm_key_vault.this.name
}

output "uri" {
  description = "Key Vault URI (e.g. KEY_VAULT_URL for invitation-service)."
  value       = azurerm_key_vault.this.vault_uri
}
