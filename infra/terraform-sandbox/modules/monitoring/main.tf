# The Log Analytics workspace every other module sends diagnostics to.
# The cluster's Container Insights data collection rule lives with the cluster (modules/aks).

resource "azurerm_log_analytics_workspace" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = var.retention_in_days
  daily_quota_gb      = var.daily_quota_gb
  tags                = var.tags
}

# Who is told when an alert fires. Created only when at least one address is given.
resource "azurerm_monitor_action_group" "this" {
  count = length(var.alert_emails) == 0 ? 0 : 1

  name                = var.action_group_name
  resource_group_name = var.resource_group_name
  short_name          = substr(replace(var.action_group_name, "-", ""), 0, 12)
  tags                = var.tags

  dynamic "email_receiver" {
    for_each = var.alert_emails
    content {
      name                    = email_receiver.key
      email_address           = email_receiver.value
      use_common_alert_schema = true
    }
  }
}
