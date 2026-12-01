variable "name" {
  description = "Server name (globally unique)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the server."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for the server."
  type        = map(string)
}

variable "server_version" {
  description = "PostgreSQL major version (e.g. \"18\")."
  type        = string
}

variable "sku_name" {
  description = "Tier and size, e.g. B_Standard_B1ms (Burstable), GP_Standard_D2ds_v5 (General Purpose)."
  type        = string
}

variable "storage_mb" {
  description = "Storage size in MB (32768 = 32 GB). Can only grow."
  type        = number
}

variable "storage_tier" {
  description = "Storage performance tier (P4 for 32 GB, ...)."
  type        = string
}

variable "zone" {
  description = "Availability zone, or null to let Azure choose."
  type        = string
  default     = null
}

variable "auto_grow_enabled" {
  description = "Grow storage automatically when it fills up."
  type        = bool
  default     = false
}

variable "backup_retention_days" {
  description = "Backup retention (7 to 35 days)."
  type        = number
  default     = 7
}

variable "geo_redundant_backup_enabled" {
  description = "Geo-redundant backups. Fixed at creation."
  type        = bool
  default     = false
}

variable "high_availability_mode" {
  description = "SameZone or ZoneRedundant, or null for no standby. Not available on Burstable."
  type        = string
  default     = null
}

variable "maintenance_window" {
  description = "Custom maintenance window (UTC, day_of_week 0 = Sunday), or null for the system-managed one."
  type = object({
    day_of_week  = number
    start_hour   = number
    start_minute = number
  })
  default = null
}

variable "delegated_subnet_id" {
  description = "Subnet delegated to Microsoft.DBforPostgreSQL/flexibleServers. Fixed at creation."
  type        = string
}

variable "private_dns_zone_id" {
  description = "Private DNS zone the server registers in (ends in .postgres.database.azure.com)."
  type        = string
}

variable "administrator_login" {
  description = "Admin user name. Fixed at creation. Null on an imported server (Terraform reads it from Azure)."
  type        = string
  default     = null
}

variable "administrator_password" {
  description = "Admin password, write-only: never stored in state. Null on an imported server."
  type        = string
  default     = null
  sensitive   = true
  ephemeral   = true
}

variable "administrator_password_version" {
  description = "Bump this number to make Terraform send a new administrator_password. Null on an imported server."
  type        = number
  default     = null
}

variable "databases" {
  description = "Databases to create, by name. Charset and collation are fixed at creation."
  type = map(object({
    charset   = optional(string, "UTF8")
    collation = optional(string, "en_US.utf8")
  }))
  default = {}
}

variable "diagnostics_enabled" {
  description = "Send the server's logs to Log Analytics."
  type        = bool
  default     = true
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for diagnostics."
  type        = string
  default     = null
}
