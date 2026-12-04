# Azure Communication Services and, when switched on, an Email Communication Service with an
# Azure-managed domain linked to it, so the apps can send email (bff-customer's invite emails).
# Data location is fixed at creation.
#
# No code here reads or passes on the connection string. It goes into Key Vault by hand until the apps move to
# managed-identity auth. The resource still exposes its keys and connection strings as attributes, so they are
# in Terraform state: treat read access to the state as secret-level access (README, "Rules").

resource "azurerm_communication_service" "this" {
  name                = var.communication_service_name
  resource_group_name = var.resource_group_name
  data_location       = var.data_location
  tags                = var.tags

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_email_communication_service" "this" {
  count = var.email_enabled ? 1 : 0

  name                = var.email_service_name
  resource_group_name = var.resource_group_name
  data_location       = var.data_location
  tags                = var.tags
}

resource "azurerm_email_communication_service_domain" "azure_managed" {
  count = var.email_enabled ? 1 : 0

  name              = "AzureManagedDomain"
  email_service_id  = azurerm_email_communication_service.this[0].id
  domain_management = "AzureManaged"
  tags              = var.tags
}

resource "azurerm_communication_service_email_domain_association" "this" {
  count = var.email_enabled ? 1 : 0

  communication_service_id = azurerm_communication_service.this.id
  email_service_domain_id  = azurerm_email_communication_service_domain.azure_managed[0].id
}

resource "azurerm_monitor_diagnostic_setting" "this" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "to-log-analytics"
  target_resource_id         = azurerm_communication_service.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}
