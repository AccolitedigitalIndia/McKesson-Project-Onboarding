# 40-platform: this environment's platform services: monitoring (Log Analytics), Key Vault, container registry,
# the static ingress IP, the storage account, ACS email, the private endpoints (Key Vault, storage and the shared
# PostgreSQL server) and the optional jump host (jump VM + Bastion, the cloud team's way in).
# Needs 30-network (subnets, private DNS zones) and 10-shared-data (the PostgreSQL server).
# 50-cluster looks its resources up by name (names from modules/conventions).
# The stateful resources have prevent_destroy: removing one must be a deliberate code change.
# Resources developers add as the code grows (Service Bus, ...) do not go here: they get their own layer (60).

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

# From 30-network.

data "azurerm_virtual_network" "this" {
  name                = local.names.virtual_network
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_subnet" "jump" {
  count = var.jump_host == null ? 0 : 1

  name                 = format(module.conventions.subnet_name_format, "jump")
  virtual_network_name = local.names.virtual_network
  resource_group_name  = data.azurerm_resource_group.this.name
}

# Only for the Basic and Standard Bastion SKUs (Developer needs no subnet).
data "azurerm_subnet" "bastion" {
  count = var.jump_host != null && try(var.jump_host.bastion_sku, "Developer") != "Developer" ? 1 : 0

  name                 = "AzureBastionSubnet"
  virtual_network_name = local.names.virtual_network
  resource_group_name  = data.azurerm_resource_group.this.name
}

data "azurerm_private_dns_zone" "key_vault" {
  name                = "privatelink.vaultcore.azure.net"
  resource_group_name = data.azurerm_resource_group.this.name
}

# From 40-platform.

data "azurerm_subnet" "private_endpoints" {
  name                 = format(module.conventions.subnet_name_format, "private-endpoints")
  virtual_network_name = local.names.virtual_network
  resource_group_name  = data.azurerm_resource_group.this.name
}

data "azurerm_private_dns_zone" "blob" {
  name                = "privatelink.blob.core.windows.net"
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_private_dns_zone" "postgresql" {
  name                = "privatelink.postgres.database.azure.com"
  resource_group_name = data.azurerm_resource_group.this.name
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

module "key_vault" {
  source = "../../modules/key-vault"

  name                       = local.names.key_vault
  resource_group_name        = data.azurerm_resource_group.this.name
  location                   = var.location
  tags                       = local.tags
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  purge_protection_enabled   = var.key_vault_purge_protection_enabled
  soft_delete_retention_days = var.key_vault_soft_delete_retention_days
  allowed_ip_ranges          = var.key_vault_allowed_ip_ranges
  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = module.monitoring.id
}

# The apps (and the jump VM) reach the vault through this endpoint, from inside the VNet.
module "key_vault_endpoint" {
  source = "../../modules/private-endpoint"

  name                = format(module.conventions.private_endpoint_name_format, "kv")
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags
  subnet_id           = data.azurerm_subnet.private_endpoints.id
  target_resource_id  = module.key_vault.id
  subresource         = "vault"
  private_dns_zone_id = data.azurerm_private_dns_zone.key_vault.id
}

module "container_registry" {
  source = "../../modules/container-registry"

  name                       = local.names.container_registry
  resource_group_name        = data.azurerm_resource_group.this.name
  location                   = var.location
  tags                       = local.tags
  sku                        = var.container_registry_sku
  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = module.monitoring.id
}

# The ingress address. Static, so DNS names (and the sign-in redirect URLs built on them) survive a
# cluster rebuild. 50-cluster lets the cluster attach it.
resource "azurerm_public_ip" "ingress" {
  count = var.ingress_public_ip_enabled ? 1 : 0

  name                = local.names.ingress_public_ip
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  domain_name_label   = var.ingress_dns_label
  tags                = local.tags

  lifecycle {
    prevent_destroy = true
  }
}

# The cloud team's way in (no VPN): jump VM with no public IP, through Azure Bastion. See modules/jump-host.
module "jump_host" {
  source = "../../modules/jump-host"
  count  = var.jump_host == null ? 0 : 1

  vm_name             = local.names.jump_vm
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags

  subnet_id          = data.azurerm_subnet.jump[0].id
  virtual_network_id = data.azurerm_virtual_network.this.id
  vm_size            = var.jump_host.vm_size
  admin_public_key   = var.jump_host.admin_public_key

  nat_gateway_enabled = var.jump_host.nat_gateway_enabled
  nat_gateway_name    = local.names.jump_nat
  nat_public_ip_name  = local.names.jump_public_ip

  bastion_name      = local.names.bastion
  bastion_sku       = var.jump_host.bastion_sku
  bastion_subnet_id = var.jump_host.bastion_sku == "Developer" ? null : data.azurerm_subnet.bastion[0].id
}

# From 10-shared-data (a different resource group, found by name).
data "azurerm_postgresql_flexible_server" "shared" {
  name                = var.shared_postgresql.server_name
  resource_group_name = var.shared_postgresql.resource_group_name
}

# This environment's way to the shared server. Its private IP lives in this VNet; the server's normal name
# resolves to it through this VNet's own privatelink zone.
module "postgresql_endpoint" {
  source = "../../modules/private-endpoint"

  name                = format(module.conventions.private_endpoint_name_format, "psql")
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags
  subnet_id           = data.azurerm_subnet.private_endpoints.id
  target_resource_id  = data.azurerm_postgresql_flexible_server.shared.id
  subresource         = "postgresqlServer"
  private_dns_zone_id = data.azurerm_private_dns_zone.postgresql.id
}

module "storage_archive" {
  source = "../../modules/storage-account"

  name                = local.names.storage_archive
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags

  replication_type                  = var.storage_archive.replication_type
  shared_access_key_enabled         = var.storage_archive.shared_access_key_enabled
  infrastructure_encryption_enabled = var.storage_archive.infrastructure_encryption_enabled
  blob_soft_delete_days             = var.storage_archive.blob_soft_delete_days
  network_bypass                    = var.storage_archive.network_bypass
  allowed_ip_ranges                 = var.storage_archive.allowed_ip_ranges
  containers                        = var.storage_archive.containers
  lifecycle_rules                   = var.storage_archive.lifecycle_rules

  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = module.monitoring.id
}

module "storage_endpoint" {
  source = "../../modules/private-endpoint"

  name                = format(module.conventions.private_endpoint_name_format, "blob")
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags
  subnet_id           = data.azurerm_subnet.private_endpoints.id
  target_resource_id  = module.storage_archive.id
  subresource         = "blob"
  private_dns_zone_id = data.azurerm_private_dns_zone.blob.id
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
  log_analytics_workspace_id = module.monitoring.id
}

# Network diagnostics. They live here, not in 30-network, because the workspace is created in this layer (after
# 30-network). NSGs: rule events and per-rule hit counts (not flow logs: those need Network Watcher, which the
# admin team enables per region). Ingress IP: DDoS notifications and reports (Azure's basic DDoS protection) and
# its metrics (traffic, SYN counts).
data "azurerm_resources" "nsgs" {
  type                = "Microsoft.Network/networkSecurityGroups"
  resource_group_name = data.azurerm_resource_group.this.name
}

resource "azurerm_monitor_diagnostic_setting" "nsg" {
  for_each = var.diagnostics_enabled ? { for r in data.azurerm_resources.nsgs.resources : r.name => r.id } : {}

  name                       = "to-log-analytics"
  target_resource_id         = each.value
  log_analytics_workspace_id = module.monitoring.id

  enabled_log {
    category_group = "allLogs"
  }
}

resource "azurerm_monitor_diagnostic_setting" "ingress_ip" {
  count = var.diagnostics_enabled && var.ingress_public_ip_enabled ? 1 : 0

  name                       = "to-log-analytics"
  target_resource_id         = azurerm_public_ip.ingress[0].id
  log_analytics_workspace_id = module.monitoring.id

  enabled_log {
    category_group = "allLogs"
  }

  enabled_metric {
    category = "AllMetrics"
  }
}
