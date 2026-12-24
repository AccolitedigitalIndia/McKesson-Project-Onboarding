output "id" {
  description = "Log Analytics workspace ID."
  value       = azurerm_log_analytics_workspace.this.id
}

output "name" {
  description = "Log Analytics workspace name."
  value       = azurerm_log_analytics_workspace.this.name
}

output "action_group_id" {
  description = "Action group ID (null when no alert e-mails are set)."
  value       = length(azurerm_monitor_action_group.this) == 0 ? null : azurerm_monitor_action_group.this[0].id
}
