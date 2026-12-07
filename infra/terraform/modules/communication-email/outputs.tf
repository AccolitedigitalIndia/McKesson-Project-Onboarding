output "communication_service_id" {
  description = "Communication Services ID."
  value       = azurerm_communication_service.this.id
}

output "sender_domain" {
  description = "Azure-managed sender domain (<guid>.azurecomm.net), for the sender address DoNotReply@<domain>. Null when email is off."
  value       = var.email_enabled ? azurerm_email_communication_service_domain.azure_managed[0].mail_from_sender_domain : null
}
