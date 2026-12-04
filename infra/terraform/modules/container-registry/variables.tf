variable "name" {
  description = "Registry name (5-50 lowercase letters or digits, globally unique)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the registry."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for the registry."
  type        = map(string)
}

variable "sku" {
  description = "Basic, Standard or Premium. Firewall rules and private endpoints need Premium."
  type        = string
  default     = "Standard"
}

variable "diagnostics_enabled" {
  description = "Send the registry's logs to Log Analytics."
  type        = bool
  default     = true
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for diagnostics."
  type        = string
  default     = null
}

variable "repository_writer_group_ids" {
  description = "Entra groups that may push and pull images, by label => group object ID."
  type        = map(string)
  default     = {}
}
