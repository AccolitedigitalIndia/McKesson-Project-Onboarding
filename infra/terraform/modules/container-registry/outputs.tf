output "id" {
  description = "Registry ID."
  value       = azurerm_container_registry.this.id
}

output "name" {
  description = "Registry name."
  value       = azurerm_container_registry.this.name
}

output "login_server" {
  description = "Registry login server (<name>.azurecr.io), the image prefix in the Helm values."
  value       = azurerm_container_registry.this.login_server
}
