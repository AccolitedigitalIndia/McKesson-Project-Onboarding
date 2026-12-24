variable "name" {
  description = "Log Analytics workspace name."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the workspace."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for the workspace."
  type        = map(string)
}

variable "retention_in_days" {
  description = "How long logs are kept (30 to 730 days)."
  type        = number
  default     = 30
}

variable "daily_quota_gb" {
  description = "Daily ingestion cap in GB. -1 means no cap."
  type        = number
  default     = -1
}

variable "action_group_name" {
  description = "Name of the alert action group."
  type        = string
  default     = "ag-alerts"
}

variable "alert_emails" {
  description = "People or a distribution list to e-mail when an alert fires, by label => address. Empty = no action group."
  type        = map(string)
  default     = {}
}
