# PostgreSQL flexible server with no public endpoint. Two ways to reach it privately, fixed at creation:
#   private endpoint   delegated_subnet_id and private_dns_zone_id are null. Each environment adds its own
#                      endpoint (modules/private-endpoint). This is what the shared non-prod server uses.
#   delegated subnet   both are set: the server sits in a subnet reserved for it.
#
# The admin password is a write-only attribute fed from an ephemeral input, so it never reaches state or a
# plan file. On an imported server (dev) leave both password inputs null: Terraform then never touches it.

resource "azurerm_postgresql_flexible_server" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags

  version      = var.server_version
  sku_name     = var.sku_name
  storage_mb   = var.storage_mb
  storage_tier = var.storage_tier
  zone         = var.zone

  auto_grow_enabled            = var.auto_grow_enabled
  backup_retention_days        = var.backup_retention_days
  geo_redundant_backup_enabled = var.geo_redundant_backup_enabled

  delegated_subnet_id           = var.delegated_subnet_id
  private_dns_zone_id           = var.private_dns_zone_id
  public_network_access_enabled = var.public_network_access_enabled

  administrator_login               = var.administrator_login
  administrator_password_wo         = var.administrator_password
  administrator_password_wo_version = var.administrator_password_version

  authentication {
    password_auth_enabled         = var.password_auth_enabled
    active_directory_auth_enabled = var.active_directory_auth_enabled
    tenant_id                     = var.active_directory_auth_enabled ? var.tenant_id : null
  }

  dynamic "high_availability" {
    for_each = var.high_availability_mode == null ? [] : [var.high_availability_mode]
    content {
      mode = high_availability.value
    }
  }

  dynamic "maintenance_window" {
    for_each = var.maintenance_window == null ? [] : [var.maintenance_window]
    content {
      day_of_week  = maintenance_window.value.day_of_week
      start_hour   = maintenance_window.value.start_hour
      start_minute = maintenance_window.value.start_minute
    }
  }

  lifecycle {
    prevent_destroy = true
    # Azure can move the server to another zone on a failover; that is not drift to undo.
    ignore_changes = [zone, high_availability[0].standby_availability_zone]
  }
}

# Optional: people sign in with their own Entra identity instead of the shared admin password. Unset until the group exists.
resource "azurerm_postgresql_flexible_server_active_directory_administrator" "this" {
  count = var.entra_administrator == null ? 0 : 1

  server_name         = azurerm_postgresql_flexible_server.this.name
  resource_group_name = var.resource_group_name
  tenant_id           = var.tenant_id
  object_id           = var.entra_administrator.object_id
  principal_name      = var.entra_administrator.name
  principal_type      = var.entra_administrator.type
}

resource "azurerm_postgresql_flexible_server_database" "this" {
  for_each = var.databases

  name      = each.key
  server_id = azurerm_postgresql_flexible_server.this.id
  charset   = each.value.charset
  collation = each.value.collation

  lifecycle {
    prevent_destroy = true
  }
}

# Server parameters (az postgres flexible-server parameter). A static parameter such as shared_preload_libraries
# needs a restart: the provider restarts the server itself after changing one. A parameter removed from this map is
# not reset to Azure's default; set it back explicitly.
resource "azurerm_postgresql_flexible_server_configuration" "this" {
  for_each = var.server_parameters

  name      = each.key
  server_id = azurerm_postgresql_flexible_server.this.id
  value     = each.value
}

resource "azurerm_monitor_diagnostic_setting" "this" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "to-log-analytics"
  target_resource_id         = azurerm_postgresql_flexible_server.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}
