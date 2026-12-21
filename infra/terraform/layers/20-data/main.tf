# 20-data: everything that holds data. PostgreSQL, the storage account, ACS email.
# Needs 10-foundation: it looks up the DB subnet, the private DNS zone and Log Analytics by name.
# Every data resource has prevent_destroy: removing one must be a deliberate code change.
#
# Dev's existing resources are adopted through imports.tf (import_existing = true); QA is built from scratch.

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

  postgresql_dns_zone_name = "${local.names.postgresql}.private.postgres.database.azure.com"
}

# From 10-foundation.

data "azurerm_subnet" "db" {
  name                 = format(module.conventions.subnet_name_format, "db")
  virtual_network_name = local.names.virtual_network
  resource_group_name  = data.azurerm_resource_group.this.name
}

data "azurerm_subnet" "storage_allowed" {
  for_each = toset(var.storage_archive.allowed_subnets)

  name                 = format(module.conventions.subnet_name_format, each.value)
  virtual_network_name = local.names.virtual_network
  resource_group_name  = data.azurerm_resource_group.this.name
}

data "azurerm_private_dns_zone" "postgresql" {
  name                = local.postgresql_dns_zone_name
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_log_analytics_workspace" "this" {
  name                = local.names.log_analytics
  resource_group_name = data.azurerm_resource_group.this.name
}

module "postgresql" {
  source = "../../modules/postgresql-flexible"

  name                = local.names.postgresql
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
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
  allowed_extensions           = var.postgresql.allowed_extensions

  delegated_subnet_id = data.azurerm_subnet.db.id
  private_dns_zone_id = data.azurerm_private_dns_zone.postgresql.id

  administrator_login            = var.postgresql.administrator_login
  administrator_password         = var.postgresql_administrator_password
  administrator_password_version = var.postgresql.administrator_password_version

  # Sign-in methods. Defaults keep today's behaviour (password only). The tenant is only used once Entra is on.
  password_auth_enabled         = var.postgresql.password_auth_enabled
  active_directory_auth_enabled = var.postgresql.active_directory_auth_enabled
  tenant_id                     = data.azurerm_client_config.current.tenant_id

  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.this.id
}

module "storage_archive" {
  source = "../../modules/storage-account"

  name                = local.names.storage_archive
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags

  replication_type          = var.storage_archive.replication_type
  shared_access_key_enabled = var.storage_archive.shared_access_key_enabled
  network_bypass            = var.storage_archive.network_bypass
  allowed_ip_ranges         = var.storage_archive.allowed_ip_ranges
  allowed_subnet_ids        = [for s in data.azurerm_subnet.storage_allowed : s.id]
  containers                = var.storage_archive.containers
  soft_delete_days          = var.storage_archive.soft_delete_days
  lifecycle_rules           = var.storage_archive.lifecycle_rules

  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.this.id
}

module "communication" {
  source = "../../modules/communication-email"

  communication_service_name = local.names.communication_service
  email_service_name         = local.names.email_service
  resource_group_name        = data.azurerm_resource_group.this.name
  tags                       = local.tags
  data_location              = var.communication.data_location
  email_enabled              = var.communication.email_enabled

  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.this.id
}
