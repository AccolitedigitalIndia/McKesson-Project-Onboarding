output "environment" {
  description = "The scope's short name."
  value       = module.conventions.environment
}

output "location" {
  description = "Azure region."
  value       = var.location
}

output "names" {
  description = "Resource names for this scope."
  value       = module.conventions.names
}

output "postgresql_server_name" {
  description = "Shared server name. Each environment's 40-platform layer looks the server up by this name."
  value       = module.postgresql.name
}

output "postgresql_fqdn" {
  description = "Host name for DATABASE_URL. Inside an environment's VNet it resolves to that VNet's private endpoint."
  value       = module.postgresql.fqdn
}

output "log_analytics_workspace_name" {
  description = "The shared workspace (Front Door and the shared server log here)."
  value       = module.monitoring.name
}
