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

variable "lifecycle_rules" {
  description = "Blob lifecycle rules: blobs under prefix (container/path/) move to the cold tier after cold_after_days and are deleted after delete_after_days (0 = never). Setting any rule creates the account's one management policy, which replaces a policy made by hand."
  type = list(object({
    name              = string
    prefix            = string
    cold_after_days   = number
    cold_tier         = optional(string, "cold")
    delete_after_days = optional(number, 0)
  }))
  default = []

  validation {
    condition     = alltrue([for r in var.lifecycle_rules : contains(["cool", "cold", "archive"], r.cold_tier)])
    error_message = "lifecycle_rules[*].cold_tier must be cool, cold or archive."
  }
  validation {
    condition     = alltrue([for r in var.lifecycle_rules : r.delete_after_days == 0 || r.delete_after_days > r.cold_after_days])
    error_message = "lifecycle_rules[*].delete_after_days must be 0 or later than cold_after_days."
  }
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

variable "infrastructure_encryption_enabled" {
  description = "Second layer of encryption at rest (infrastructure encryption). Fixed at creation."
  type        = bool
  default     = true
}

variable "blob_versioning_enabled" {
  description = "Keep previous versions of blobs, so an overwrite or delete can be undone."
  type        = bool
  default     = true
}

variable "blob_soft_delete_days" {
  description = "Days a deleted blob or container can be recovered (1 to 365)."
  type        = number
  default     = 14
}
