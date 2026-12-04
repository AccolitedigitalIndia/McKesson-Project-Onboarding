output "id" {
  description = "VNet ID."
  value       = azurerm_virtual_network.this.id
}

output "name" {
  description = "VNet name."
  value       = azurerm_virtual_network.this.name
}

output "subnet_ids" {
  description = "Subnet IDs by purpose (aks, db, ...)."
  value       = { for k, s in azurerm_subnet.this : k => s.id }
}

output "private_dns_zone_ids" {
  description = "Private DNS zone IDs by key."
  value       = { for k, z in azurerm_private_dns_zone.this : k => z.id }
}
