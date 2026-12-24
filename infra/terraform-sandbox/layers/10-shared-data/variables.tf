variable "environment" {
  description = "The scope's short name: nonprod for the shared non-prod resources."
  type        = string
}

variable "location" {
  description = "Azure region for the shared resources. A private endpoint must be in the same region as its VNet, so keep it equal to the environments' region."
  type        = string
}

variable "tags" {
  description = "The scope's standard tags. See modules/conventions."
  type        = map(string)
}

variable "name_overrides" {
  description = "Exact names for resources that must not follow the naming rule. See modules/conventions."
  type        = map(string)
  default     = {}
}

variable "resource_group_name" {
  description = "The shared data resource group. Created by hand, never managed here."
  type        = string
}

variable "diagnostics_enabled" {
  description = "Create diagnostic settings that send each resource's logs to Log Analytics."
  type        = bool
  default     = true
}

# Set in common.tfvars for every layer; not used by this one.
# tflint-ignore: terraform_unused_declarations
variable "ingress_public_ip_enabled" {
  description = "Not used here (set in common.tfvars for every layer)."
  type        = bool
  default     = true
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

variable "alert_emails" {
  description = "Who is e-mailed when an alert fires, by label => address. Empty = no action group and no alerts."
  type        = map(string)
  default     = {}
}

variable "postgresql" {
  description = "The shared PostgreSQL flexible server. Meaning of each field: modules/postgresql-flexible/variables.tf. databases: one per environment that uses the server."
  type = object({
    location                     = optional(string) # region of the server; default: the scope's location
    server_version               = string
    sku_name                     = string
    storage_mb                   = number
    storage_tier                 = string
    zone                         = optional(string)
    auto_grow_enabled            = optional(bool, false)
    backup_retention_days        = optional(number, 7)
    geo_redundant_backup_enabled = optional(bool, false)
    high_availability_mode       = optional(string)
    maintenance_window = optional(object({
      day_of_week  = number
      start_hour   = number
      start_minute = number
    }))
    administrator_login            = string
    administrator_password_version = number
    password_auth_enabled          = optional(bool, true)
    active_directory_auth_enabled  = optional(bool, true)
    entra_administrator = optional(object({
      object_id = string
      name      = string
      type      = optional(string, "Group")
    }))
    databases = optional(map(object({
      charset   = optional(string, "UTF8")
      collation = optional(string, "en_US.utf8")
    })), {})
    server_parameters = optional(map(string), {})
  })
}

variable "postgresql_administrator_password" {
  description = "PostgreSQL admin password. Set through TF_VAR_postgresql_administrator_password, never in a file. Write-only: never stored in state."
  type        = string
  sensitive   = true
  ephemeral   = true
}
