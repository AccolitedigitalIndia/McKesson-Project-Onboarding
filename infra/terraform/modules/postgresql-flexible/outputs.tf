output "id" {
  description = "Server ID."
  value       = azurerm_postgresql_flexible_server.this.id
}

output "name" {
  description = "Server name."
  value       = azurerm_postgresql_flexible_server.this.name
}

output "fqdn" {
  description = "Host name for DATABASE_URL (resolves privately, inside the VNet)."
  value       = azurerm_postgresql_flexible_server.this.fqdn
}
