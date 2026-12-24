output "client_id" {
  description = "Client ID, for the GitHub repository variable DEPLOY_CLIENT_ID_<ENV>."
  value       = azurerm_user_assigned_identity.this.client_id
}

output "principal_id" {
  description = "Object ID of the identity's service principal."
  value       = azurerm_user_assigned_identity.this.principal_id
}
