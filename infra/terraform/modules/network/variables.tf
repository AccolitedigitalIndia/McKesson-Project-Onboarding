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

variable "subnets" {
  description = <<-EOT
    Subnets by purpose (the purpose goes into the name: aks -> snet-aks-<env>).
      address_prefixes                 the subnet's ranges
      delegation                       { service, actions, name = "delegation" } for a delegated subnet (e.g. PostgreSQL)
      service_endpoints                e.g. ["Microsoft.KeyVault", "Microsoft.Storage"]
      default_outbound_access_enabled  Azure's default outbound access (true is Azure's default)
      network_security_group           create a network security group for this subnet
      security_rules                   inbound/outbound rules for that network security group
  EOT
  type = map(object({
    address_prefixes = list(string)
    delegation = optional(object({
      name    = optional(string, "delegation") # the delegation's own name (an existing subnet keeps its name)
      service = string
      actions = list(string)
    }))
    service_endpoints               = optional(list(string), [])
    default_outbound_access_enabled = optional(bool, true)
    network_security_group          = optional(bool, true)
    security_rules = optional(list(object({
      name                       = string
      priority                   = number
      direction                  = string
      access                     = string
      protocol                   = string
      source_address_prefix      = string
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
