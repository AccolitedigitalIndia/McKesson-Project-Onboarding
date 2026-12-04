variable "name" {
  description = "Storage account name (3-24 lowercase letters or digits, globally unique)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the account."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for the account."
  type        = map(string)
}

variable "replication_type" {
  description = "LRS, ZRS, GRS, ..."
  type        = string
  default     = "LRS"
}

variable "shared_access_key_enabled" {
  description = "Allow account-key and SAS access. Off for new accounts: the apps sign in with their managed identity."
  type        = bool
  default     = false
}

variable "network_bypass" {
  description = "Traffic allowed past the firewall regardless of the rules (AzureServices, Logging, Metrics, None)."
  type        = list(string)
  default     = ["AzureServices"]
}

variable "allowed_ip_ranges" {
  description = "Public IP ranges allowed through the firewall (no private ranges, no /31 or /32: use the bare IP)."
  type        = list(string)
  default     = []
}

variable "allowed_subnet_ids" {
  description = "Subnets allowed through the firewall. Each needs the Microsoft.Storage service endpoint."
  type        = list(string)
  default     = []
}

variable "containers" {
  description = "Private blob containers to create."
  type        = list(string)
  default     = []
}

variable "diagnostics_enabled" {
  description = "Send blob logs to Log Analytics."
  type        = bool
  default     = true
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for diagnostics."
  type        = string
  default     = null
}
