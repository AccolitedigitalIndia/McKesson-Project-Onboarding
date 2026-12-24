# The VNet, its subnets, one network security group and one route table (UDR) per subnet (where switched on) and
# the private DNS zones linked to the VNet. Subnets are separate resources, never inline in the VNet.
#
# Not managed here: VNet peerings.

resource "azurerm_virtual_network" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  address_space       = var.address_space
  tags                = var.tags
}

resource "azurerm_subnet" "this" {
  for_each = var.subnets

  name                              = coalesce(each.value.name, format(var.subnet_name_format, each.key))
  resource_group_name               = var.resource_group_name
  virtual_network_name              = azurerm_virtual_network.this.name
  address_prefixes                  = each.value.address_prefixes
  default_outbound_access_enabled   = each.value.default_outbound_access_enabled
  private_endpoint_network_policies = each.value.private_endpoint_network_policies

  dynamic "service_endpoint" {
    for_each = toset(each.value.service_endpoints)
    content {
      service = service_endpoint.value
    }
  }

  dynamic "delegation" {
    for_each = each.value.delegation == null ? [] : [each.value.delegation]
    content {
      name = "delegation"
      service_delegation {
        name    = delegation.value.service
        actions = delegation.value.actions
      }
    }
  }

  # Recreated with the VNet when it moves region: the VNet keeps its name (and ID), so nothing else would tell
  # Terraform that deleting the old VNet took this with it.
  lifecycle {
    replace_triggered_by = [azurerm_virtual_network.this.location]
  }
}

locals {
  nsg_subnets = { for k, s in var.subnets : k => s if s.network_security_group }
  rt_subnets  = { for k, s in var.subnets : k => s if s.route_table }

  # Azure DNS drops tag names with spaces (e.g. "Project cost") without an error, so leave them off private
  # DNS zones and their links; otherwise every plan shows them as a change.
  dns_tags = { for k, v in var.tags : k => v if !strcontains(k, " ") }
}

resource "azurerm_network_security_group" "this" {
  for_each = local.nsg_subnets

  name                = format(var.nsg_name_format, each.key)
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags

  dynamic "security_rule" {
    for_each = each.value.security_rules
    content {
      name                       = security_rule.value.name
      priority                   = security_rule.value.priority
      direction                  = security_rule.value.direction
      access                     = security_rule.value.access
      protocol                   = security_rule.value.protocol
      source_address_prefix      = security_rule.value.source_address_prefixes == null ? security_rule.value.source_address_prefix : null
      source_address_prefixes    = security_rule.value.source_address_prefixes
      source_port_range          = security_rule.value.source_port_range
      destination_address_prefix = security_rule.value.destination_address_prefix
      # Azure rejects "*" inside a list (SecurityRuleParameterContainsInvalidPortRanges): a lone "*" goes in the
      # singular field, anything else in the list.
      destination_port_range  = join(",", security_rule.value.destination_port_ranges) == "*" ? "*" : null
      destination_port_ranges = join(",", security_rule.value.destination_port_ranges) == "*" ? null : security_rule.value.destination_port_ranges
      description             = security_rule.value.description
    }
  }
}

resource "azurerm_subnet_network_security_group_association" "this" {
  for_each = local.nsg_subnets

  subnet_id                 = azurerm_subnet.this[each.key].id
  network_security_group_id = azurerm_network_security_group.this[each.key].id

  lifecycle {
    replace_triggered_by = [azurerm_virtual_network.this.location]
  }
}

# A route table (UDR) per subnet, empty for now. It costs nothing and changes no traffic: Azure's system routes
# still apply. It is there so that forcing egress through a firewall or NVA later (a 0.0.0.0/0 route) is a
# one-line change per subnet instead of a rebuild. Do not add a default route without a firewall behind it.
resource "azurerm_route_table" "this" {
  for_each = local.rt_subnets

  name                          = format(var.route_table_name_format, each.key)
  resource_group_name           = var.resource_group_name
  location                      = var.location
  bgp_route_propagation_enabled = true
  tags                          = var.tags

  dynamic "route" {
    for_each = each.value.routes
    content {
      name                   = route.value.name
      address_prefix         = route.value.address_prefix
      next_hop_type          = route.value.next_hop_type
      next_hop_in_ip_address = route.value.next_hop_in_ip_address
    }
  }
}

resource "azurerm_subnet_route_table_association" "this" {
  for_each = local.rt_subnets

  subnet_id      = azurerm_subnet.this[each.key].id
  route_table_id = azurerm_route_table.this[each.key].id

  lifecycle {
    replace_triggered_by = [azurerm_virtual_network.this.location]
  }
}

resource "azurerm_private_dns_zone" "this" {
  for_each = var.private_dns_zones

  name                = each.value.name
  resource_group_name = var.resource_group_name
  tags                = local.dns_tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "this" {
  for_each = var.private_dns_zones

  name                 = coalesce(each.value.link_name, "${var.name}-link")
  private_dns_zone_id  = azurerm_private_dns_zone.this[each.key].id
  virtual_network_id   = azurerm_virtual_network.this.id
  registration_enabled = false
  tags                 = local.dns_tags

  lifecycle {
    replace_triggered_by = [azurerm_virtual_network.this.location]
  }
}
