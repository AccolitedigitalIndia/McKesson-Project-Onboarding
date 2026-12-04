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

# For the Helm values (infra/devops) and the other layers.

output "tenant_id" {
  description = "Entra tenant ID (the Helm chart's keyVault.tenantId)."
  value       = data.azurerm_client_config.current.tenant_id
}

output "key_vault_name" {
  description = "Key Vault name (keyVault.name)."
  value       = module.key_vault.name
}

output "key_vault_uri" {
  description = "Key Vault URI."
  value       = module.key_vault.uri
}

output "container_registry_login_server" {
  description = "Registry login server, the image prefix."
  value       = module.container_registry.login_server
}

output "ingress_ip" {
  description = "Static ingress IP address (null when off). The host names point at it."
  value       = var.ingress_public_ip_enabled ? azurerm_public_ip.ingress[0].ip_address : null
}

output "subnet_ids" {
  description = "Subnet IDs by purpose."
  value       = module.network.subnet_ids
}
