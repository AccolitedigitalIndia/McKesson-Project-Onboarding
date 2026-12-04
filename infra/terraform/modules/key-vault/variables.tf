variable "name" {
  description = "Key Vault name (3-24 characters, globally unique)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the vault."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for the vault."
  type        = map(string)
}

variable "tenant_id" {
  description = "Entra tenant the vault trusts."
  type        = string
}

variable "soft_delete_retention_days" {
  description = "Days a deleted vault or secret can be recovered (7 to 90). Fixed once the vault exists."
  type        = number
  default     = 90
}

variable "purge_protection_enabled" {
  description = "Stops anyone purging a deleted vault or secret before the retention ends. Cannot be turned off again."
  type        = bool
}

variable "public_network_access_enabled" {
  description = "Public endpoint on, filtered by the firewall below. Off means private endpoints only."
  type        = bool
  default     = true
}

variable "allowed_ip_ranges" {
  description = "IP ranges allowed through the firewall, as CIDR (e.g. 203.0.113.10/32)."
  type        = list(string)
  default     = []
}

variable "allowed_subnet_ids" {
  description = "Subnets allowed through the firewall. Each needs the Microsoft.KeyVault service endpoint."
  type        = list(string)
  default     = []
}

variable "diagnostics_enabled" {
  description = "Send the vault's audit logs to Log Analytics."
  type        = bool
  default     = true
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for diagnostics."
  type        = string
  default     = null
}

variable "secrets_officer_group_ids" {
  description = "Entra groups that may read and write secrets, by label => group object ID. Granting needs Owner (or RBAC Administrator) on the resource group."
  type        = map(string)
  default     = {}
}
