# Shared inputs: every layer declares these, and envs/<env>/common.tfvars sets them.

variable "environment" {
  description = "Short environment name (dev, qa)."
  type        = string
}

variable "location" {
  description = "Azure region for this environment's resources."
  type        = string
}

variable "tags" {
  description = "The environment's standard tags. See modules/conventions."
  type        = map(string)
}

variable "name_overrides" {
  description = "Exact names for existing resources that do not follow the naming rule. See modules/conventions."
  type        = map(string)
  default     = {}
}

variable "resource_group_name" {
  description = "The environment's resource group. Created by hand, never managed here: Terraform only looks it up."
  type        = string
}

variable "import_existing" {
  description = "Adopt resources that already exist in Azure (dev) through the import blocks in imports.tf. Off for an environment Terraform builds from scratch (QA)."
  type        = bool
  default     = false
}

variable "diagnostics_enabled" {
  description = "Create diagnostic settings that send each resource's logs to Log Analytics."
  type        = bool
  default     = true
}

variable "ingress_public_ip_enabled" {
  description = "A static public IP for the cluster's ingress (created in 10-foundation, attached in 30-cluster)."
  type        = bool
  default     = true
}

# 10-foundation inputs (envs/<env>/foundation.tfvars).

variable "address_space" {
  description = "VNet address ranges. Must not overlap the other environments' VNets."
  type        = list(string)
}

variable "subnets" {
  description = "Subnets by purpose (aks, db, ...). Shape and meaning: modules/network, variable subnets."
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

  validation {
    condition     = contains(keys(var.subnets), "aks") && contains(keys(var.subnets), "db")
    error_message = "subnets needs an \"aks\" subnet (cluster nodes) and a \"db\" subnet (PostgreSQL); 20-data and 30-cluster look them up by those names."
  }
}

variable "postgresql_dns_link_name" {
  description = "Name of the link between the PostgreSQL private DNS zone and the VNet. Null for the default (<vnet>-link); set for an existing link."
  type        = string
  default     = null
}

variable "log_analytics_retention_in_days" {
  description = "Log retention in days (30 to 730)."
  type        = number
  default     = 30
}

variable "log_analytics_daily_quota_gb" {
  description = "Daily ingestion cap in GB. -1 means no cap."
  type        = number
  default     = -1
}

variable "key_vault_purge_protection_enabled" {
  description = "Purge protection on the Key Vault. Cannot be turned off once on."
  type        = bool
}

variable "key_vault_soft_delete_retention_days" {
  description = "Soft-delete retention for the Key Vault (7 to 90 days). Fixed once the vault exists."
  type        = number
  default     = 90
}

variable "key_vault_allowed_ip_ranges" {
  description = "Public IPs allowed through the Key Vault firewall, as CIDR (x.x.x.x/32). Change by pull request, never in the portal."
  type        = list(string)
  default     = []
}

variable "key_vault_allowed_subnets" {
  description = "Subnets of this VNet, by purpose, allowed through the Key Vault firewall. Each needs the Microsoft.KeyVault service endpoint."
  type        = list(string)
  default     = []
}

variable "key_vault_allowed_external_subnets" {
  description = "Subnets outside this VNet (same subscription) allowed through the Key Vault firewall, e.g. an AKS-managed VNet."
  type = list(object({
    resource_group_name  = string
    virtual_network_name = string
    subnet_name          = string
  }))
  default = []
}

variable "key_vault_secrets_officer_group_ids" {
  description = "Entra groups that may read and write the vault's secrets, by label => group object ID."
  type        = map(string)
  default     = {}
}

variable "container_registry_writer_group_ids" {
  description = "Entra groups that may push and pull images in the registry, by label => group object ID."
  type        = map(string)
  default     = {}
}

variable "container_registry_sku" {
  description = "Registry SKU: Basic, Standard or Premium."
  type        = string
  default     = "Standard"
}
