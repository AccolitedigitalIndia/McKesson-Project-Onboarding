# 10-foundation: network, monitoring, Key Vault, container registry and the static ingress IP.
# Applied first; 20-data and 30-cluster look its resources up by name (names from modules/conventions).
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

  # The private DNS zone the PostgreSQL server (20-data) registers in.
  postgresql_dns_zone_name = "${local.names.postgresql}.private.postgres.database.azure.com"

  key_vault_external_subnet_ids = [
    for s in var.key_vault_allowed_external_subnets :
    "/subscriptions/${data.azurerm_client_config.current.subscription_id}/resourceGroups/${s.resource_group_name}/providers/Microsoft.Network/virtualNetworks/${s.virtual_network_name}/subnets/${s.subnet_name}"
  ]
  key_vault_subnet_ids = concat(
    [for k in var.key_vault_allowed_subnets : module.network.subnet_ids[k]],
    local.key_vault_external_subnet_ids,
  )
}

module "monitoring" {
  source = "../../modules/monitoring"

  name                = local.names.log_analytics
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags
  retention_in_days   = var.log_analytics_retention_in_days
  daily_quota_gb      = var.log_analytics_daily_quota_gb
}

module "network" {
  source = "../../modules/network"

  name                = local.names.virtual_network
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags
  address_space       = var.address_space
  subnet_name_format  = module.conventions.subnet_name_format
  nsg_name_format     = module.conventions.nsg_name_format
  subnets             = var.subnets

  private_dns_zones = {
    postgresql = {
      name      = local.postgresql_dns_zone_name
      link_name = var.postgresql_dns_link_name
    }
  }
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
  allowed_subnet_ids         = local.key_vault_subnet_ids
  secrets_officer_group_ids  = var.key_vault_secrets_officer_group_ids
  diagnostics_enabled        = var.diagnostics_enabled
  log_analytics_workspace_id = module.monitoring.id
}

module "container_registry" {
  source = "../../modules/container-registry"

  name                        = local.names.container_registry
  resource_group_name         = data.azurerm_resource_group.this.name
  location                    = var.location
  tags                        = local.tags
  sku                         = var.container_registry_sku
  repository_writer_group_ids = var.container_registry_writer_group_ids
  diagnostics_enabled         = var.diagnostics_enabled
  log_analytics_workspace_id  = module.monitoring.id
}

# The ingress address. Static, so DNS names (and the sign-in redirect URLs built on them) survive a
# cluster rebuild. 30-cluster lets the cluster attach it.
resource "azurerm_public_ip" "ingress" {
  count = var.ingress_public_ip_enabled ? 1 : 0

  name                = local.names.ingress_public_ip
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.tags

  lifecycle {
    prevent_destroy = true
  }
}
