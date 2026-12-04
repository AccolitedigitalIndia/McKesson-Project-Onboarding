# Adopts dev's existing resources into state instead of creating them. Only when import_existing = true
# (envs/dev/common.tfvars); in QA every block below has nothing to import.
#
# An import changes nothing in Azure by itself. The plan lists each resource as "will be imported", plus any
# setting where the code differs from Azure. Expected on dev's first plan: tag updates only (the code adds
# ManagedBy/Repo, drops "Phase2", writes TicketID). Anything else means the code does not match Azure yet:
# fix the settings in envs/dev/, not Azure. Never apply a dev plan that destroys or replaces anything.
#
# Once dev's import has been applied, these blocks import nothing (the resources are already in state).

locals {
  import_once = var.import_existing ? toset(["existing"]) : toset([])
  rg_id       = data.azurerm_resource_group.this.id
}

import {
  for_each = local.import_once
  to       = module.monitoring.azurerm_log_analytics_workspace.this
  id       = "${local.rg_id}/providers/Microsoft.OperationalInsights/workspaces/${local.names.log_analytics}"
}

import {
  for_each = local.import_once
  to       = module.network.azurerm_virtual_network.this
  id       = "${local.rg_id}/providers/Microsoft.Network/virtualNetworks/${local.names.virtual_network}"
}

import {
  for_each = var.import_existing ? var.subnets : {}
  to       = module.network.azurerm_subnet.this[each.key]
  id       = "${local.rg_id}/providers/Microsoft.Network/virtualNetworks/${local.names.virtual_network}/subnets/${format(module.conventions.subnet_name_format, each.key)}"
}

import {
  for_each = local.import_once
  to       = module.network.azurerm_private_dns_zone.this["postgresql"]
  id       = "${local.rg_id}/providers/Microsoft.Network/privateDnsZones/${local.postgresql_dns_zone_name}"
}

import {
  for_each = local.import_once
  to       = module.network.azurerm_private_dns_zone_virtual_network_link.this["postgresql"]
  id       = "${local.rg_id}/providers/Microsoft.Network/privateDnsZones/${local.postgresql_dns_zone_name}/virtualNetworkLinks/${coalesce(var.postgresql_dns_link_name, "${local.names.virtual_network}-link")}"
}

import {
  for_each = local.import_once
  to       = module.key_vault.azurerm_key_vault.this
  id       = "${local.rg_id}/providers/Microsoft.KeyVault/vaults/${local.names.key_vault}"
}

import {
  for_each = local.import_once
  to       = module.container_registry.azurerm_container_registry.this
  id       = "${local.rg_id}/providers/Microsoft.ContainerRegistry/registries/${local.names.container_registry}"
}
