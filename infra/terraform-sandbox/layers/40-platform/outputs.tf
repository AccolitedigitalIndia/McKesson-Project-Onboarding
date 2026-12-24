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

output "ingress_fqdn" {
  description = "Azure name of the ingress IP (<label>.<region>.cloudapp.azure.com), null when no ingress_dns_label is set."
  value       = var.ingress_public_ip_enabled ? azurerm_public_ip.ingress[0].fqdn : null
}

output "jump_host" {
  description = "How the cloud team gets in: the VM to open in the portal through Bastion, and the fixed outbound IP to allow on firewalls (null when there is no jump host)."
  value = var.jump_host == null ? null : {
    vm_name             = module.jump_host[0].vm_name
    private_ip_address  = module.jump_host[0].private_ip_address
    outbound_ip_address = module.jump_host[0].outbound_ip_address
  }
}

# For the apps' settings.

output "postgresql_fqdn" {
  description = "Shared PostgreSQL host name for DATABASE_URL. Inside this VNet it resolves to this environment's private endpoint."
  value       = data.azurerm_postgresql_flexible_server.shared.fqdn
}

output "postgresql_endpoint_ip" {
  description = "Private IP of this environment's endpoint to the shared server."
  value       = module.postgresql_endpoint.private_ip_address
}

output "storage_archive_blob_endpoint" {
  description = "Blob endpoint of the storage account (e.g. OKTA_ARCHIVE_ACCOUNT_URL)."
  value       = module.storage_archive.blob_endpoint
}

output "email_sender_domain" {
  description = "Azure-managed sender domain for ACS email (null when email is off)."
  value       = module.communication.sender_domain
}
