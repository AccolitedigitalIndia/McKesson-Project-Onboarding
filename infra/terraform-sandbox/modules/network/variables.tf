variable "name" {
  description = "VNet name."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the VNet, its subnets, network security groups and private DNS zones."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for every resource this module creates."
  type        = map(string)
}

variable "address_space" {
  description = "VNet address ranges."
  type        = list(string)
}

variable "subnet_name_format" {
  description = "format() pattern for subnet names, from modules/conventions (snet-%s-<env>)."
  type        = string
}

variable "nsg_name_format" {
  description = "format() pattern for network security group names, from modules/conventions (nsg-%s-<env>)."
  type        = string
}

variable "route_table_name_format" {
  description = "format() pattern for route table names, from modules/conventions (rt-%s-<env>)."
  type        = string
}

variable "subnets" {
  description = <<-EOT
    Subnets by purpose (the purpose goes into the name: aks-frontend -> snet-aks-frontend-<env>).
      name                             exact subnet name, for the ones Azure names itself (AzureBastionSubnet)
      address_prefixes                 the subnet's ranges
      delegation                       { service, actions } for a delegated subnet (e.g. PostgreSQL)
      service_endpoints                e.g. ["Microsoft.KeyVault", "Microsoft.Storage"]
      default_outbound_access_enabled  Azure's default outbound access (true is Azure's default)
      network_security_group           create a network security group for this subnet
      security_rules                   inbound/outbound rules for that network security group
      route_table                      create an (empty) route table for this subnet
      routes                           routes of that route table
      private_endpoint_network_policies  Enabled on the subnet that holds private endpoints, so NSG rules apply to them
  EOT
  type = map(object({
    name             = optional(string)
    address_prefixes = list(string)
    delegation = optional(object({
      service = string
      actions = list(string)
    }))
    service_endpoints                 = optional(list(string), [])
    default_outbound_access_enabled   = optional(bool, true)
    network_security_group            = optional(bool, true)
    route_table                       = optional(bool, false)
    private_endpoint_network_policies = optional(string, "Disabled")
    routes = optional(list(object({
      name                   = string
      address_prefix         = string
      next_hop_type          = string
      next_hop_in_ip_address = optional(string)
    })), [])
    security_rules = optional(list(object({
      name                       = string
      priority                   = number
      direction                  = string
      access                     = string
      protocol                   = string
      source_address_prefix      = optional(string)
      source_address_prefixes    = optional(list(string))
      source_port_range          = optional(string, "*")
      destination_address_prefix = optional(string, "*")
      destination_port_ranges    = list(string)
      description                = optional(string)
    })), [])
  }))
}

variable "private_dns_zones" {
  description = <<-EOT
    Private DNS zones linked to this VNet, by key. Auto-registration is always off.
      name       the zone name (e.g. <server>.private.postgres.database.azure.com)
      link_name  name of the link to this VNet (default: <vnet name>-link)
  EOT
  type = map(object({
    name      = string
    link_name = optional(string)
  }))
  default = {}
}
