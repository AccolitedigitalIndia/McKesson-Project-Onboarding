variable "communication_service_name" {
  description = "Communication Services resource name."
  type        = string
}

variable "email_service_name" {
  description = "Email Communication Service name."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for both resources."
  type        = string
}

variable "tags" {
  description = "Tags for every resource this module creates."
  type        = map(string)
}

variable "data_location" {
  description = "Where the service stores its data, e.g. \"Asia Pacific\", \"India\", \"United States\". Fixed at creation."
  type        = string
}

variable "email_enabled" {
  description = "Create the email service and Azure-managed domain and link them, so the apps can send email."
  type        = bool
  default     = true
}

variable "diagnostics_enabled" {
  description = "Send the service's logs to Log Analytics."
  type        = bool
  default     = true
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for diagnostics."
  type        = string
  default     = null
}
