output "vm_id" {
  description = "Jump VM ID."
  value       = azurerm_linux_virtual_machine.this.id
}

output "vm_name" {
  description = "Jump VM name."
  value       = azurerm_linux_virtual_machine.this.name
}

output "private_ip_address" {
  description = "The VM's private IP."
  value       = azurerm_network_interface.this.private_ip_address
}

output "outbound_ip_address" {
  description = "The fixed IP the jump subnet reaches the internet from (null without a NAT gateway). Allow it on the Kubernetes API server and other firewalls."
  value       = var.nat_gateway_enabled ? azurerm_public_ip.nat[0].ip_address : null
}

output "bastion_id" {
  description = "Bastion host ID."
  value       = azurerm_bastion_host.this.id
}
