# 30-network: this environment's VNet, subnets (each with a network security group and a route table) and the
# private DNS zones for the private endpoints. Nothing here holds data: it changes rarely, and a mistake can cut
# off everything, so it is a layer of its own. 40-platform and 50-cluster look its resources up by name
# (names from modules/conventions).

module "conventions" {
  source = "../../modules/conventions"

  environment    = var.environment
  tags           = var.tags
  name_overrides = var.name_overrides
}

data "azurerm_resource_group" "this" {
  name = var.resource_group_name
}

locals {
  names = module.conventions.names
  tags  = module.conventions.tags

  # Private DNS zones for the private endpoints in this VNet. One set per VNet, on purpose: each environment's
  # VNet resolves the same service name to its own endpoint's IP (README, "DNS"). 40-platform looks them up by name.
  private_dns_zones = {
    key_vault  = { name = "privatelink.vaultcore.azure.net" }
    blob       = { name = "privatelink.blob.core.windows.net" }
    postgresql = { name = "privatelink.postgres.database.azure.com" }
  }
}

module "network" {
  source = "../../modules/network"

  name                    = local.names.virtual_network
  resource_group_name     = data.azurerm_resource_group.this.name
  location                = var.location
  tags                    = local.tags
  address_space           = var.address_space
  subnet_name_format      = module.conventions.subnet_name_format
  nsg_name_format         = module.conventions.nsg_name_format
  route_table_name_format = module.conventions.route_table_name_format
  subnets                 = var.subnets
  private_dns_zones       = local.private_dns_zones
}
