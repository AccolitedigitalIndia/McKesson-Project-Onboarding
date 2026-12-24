output "id" {
  description = "Private endpoint ID."
  value       = azurerm_private_endpoint.this.id
}

output "private_ip_address" {
  description = "The endpoint's private IP."
  value       = azurerm_private_endpoint.this.private_service_connection[0].private_ip_address
}
