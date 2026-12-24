# 10-shared-data: what several environments share inside one scope. For non-prod that is ONE PostgreSQL flexible
# server holding a database per environment (sandbox, dev, qa, stage), plus the Log Analytics workspace the shared
# resources (this server, Front Door) log to.
#
# Scope, not environment: run with envs/nonprod. The server has no network of its own (no public endpoint, no
# delegated subnet): each environment's 40-platform layer adds a private endpoint to it from that environment's VNet.
# That keeps every VNet isolated (no peering) while all of them reach the one server. The choice between
# private endpoint and delegated subnet is fixed at creation.
#
# Every environment reaches the WHOLE server: separation between environments is by database and role, not by
# network. One database and one role per environment; no shared logins.

module "conventions" {
  source = "../../modules/conventions"

  environment    = var.environment
  tags           = var.tags
  name_overrides = var.name_overrides
}

data "azurerm_client_config" "current" {}

data "azurerm_resource_group" "this" {
  name = var.resource_group_name
}

locals {
  names = module.conventions.names
  tags  = module.conventions.tags
}

module "monitoring" {
  source = "../../modules/monitoring"

  name                = local.names.log_analytics
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags
  retention_in_days   = var.log_analytics_retention_in_days
  daily_quota_gb      = var.log_analytics_daily_quota_gb
  action_group_name   = local.names.action_group
  alert_emails        = var.alert_emails
}

module "postgresql" {
  source = "../../modules/postgresql-flexible"

  name                = local.names.postgresql
  resource_group_name = data.azurerm_resource_group.this.name
  location            = coalesce(var.postgresql.location, var.location)
  tags                = local.tags

  server_version               = var.postgresql.server_version
  sku_name                     = var.postgresql.sku_name
  storage_mb                   = var.postgresql.storage_mb
  storage_tier                 = var.postgresql.storage_tier
  zone                         = var.postgresql.zone
  auto_grow_enabled            = var.postgresql.auto_grow_enabled
  backup_retention_days        = var.postgresql.backup_retention_days
  geo_redundant_backup_enabled = var.postgresql.geo_redundant_backup_enabled
  high_availability_mode       = var.postgresql.high_availability_mode
  maintenance_window           = var.postgresql.maintenance_window
  databases                    = var.postgresql.databases
  server_parameters            = var.postgresql.server_parameters

  # Private endpoints only: no delegated subnet, no private DNS zone here, no public endpoint.
  delegated_subnet_id           = null
  private_dns_zone_id           = null
  public_network_access_enabled = false

  administrator_login            = var.postgresql.administrator_login
  administrator_password         = var.postgresql_administrator_password
  administrator_password_version = var.postgresql.administrator_password_version

  password_auth_enabled         = var.postgresql.password_auth_enabled
  active_directory_auth_enabled = var.postgresql.active_directory_auth_enabled
  entra_administrator           = var.postgresql.entra_administrator
  tenant_id                     = data.azurerm_client_config.current.tenant_id

  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = module.monitoring.id
}

# Alerts. A burstable server (B1ms) runs out of CPU credits under steady load and then slows to a crawl, which
# looks like an application fault: the credits alert catches it first. Created only when someone is told.
locals {
  # Decided from the input, which is known at plan time (the action group id is known only after it is created).
  alerts = length(var.alert_emails) == 0 ? {} : {
    cpu = {
      metric    = "cpu_percent"
      operator  = "GreaterThan"
      threshold = 80
      window    = "PT15M"
    }
    storage = {
      metric    = "storage_percent"
      operator  = "GreaterThan"
      threshold = 85
      window    = "PT15M"
    }
    credits = {
      metric    = "cpu_credits_remaining"
      operator  = "LessThan"
      threshold = 20
      window    = "PT15M"
    }
  }
}

resource "azurerm_monitor_metric_alert" "postgresql" {
  for_each = local.alerts

  name                = "alert-${local.names.postgresql}-${each.key}"
  resource_group_name = data.azurerm_resource_group.this.name
  scopes              = [module.postgresql.id]
  description         = "${each.value.metric} ${each.value.operator} ${each.value.threshold} on ${local.names.postgresql}"
  severity            = 2
  frequency           = "PT5M"
  window_size         = each.value.window
  tags                = local.tags

  criteria {
    metric_namespace = "Microsoft.DBforPostgreSQL/flexibleServers"
    metric_name      = each.value.metric
    aggregation      = "Average"
    operator         = each.value.operator
    threshold        = each.value.threshold
  }

  action {
    action_group_id = module.monitoring.action_group_id
  }
}
