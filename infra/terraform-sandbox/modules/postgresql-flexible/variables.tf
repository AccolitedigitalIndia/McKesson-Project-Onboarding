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
  description = "Subnet delegated to Microsoft.DBforPostgreSQL/flexibleServers, or null to use private endpoints instead. Fixed at creation."
  type        = string
  default     = null
}

variable "private_dns_zone_id" {
  description = "Private DNS zone the server registers in (ends in .postgres.database.azure.com), or null with private endpoints."
  type        = string
  default     = null

  validation {
    condition     = (var.delegated_subnet_id == null) == (var.private_dns_zone_id == null)
    error_message = "delegated_subnet_id and private_dns_zone_id go together: set both (delegated subnet) or neither (private endpoints)."
  }
}

variable "public_network_access_enabled" {
  description = "Public endpoint. Off: private access only (delegated subnet or private endpoints)."
  type        = bool
  default     = false
}

variable "entra_administrator" {
  description = "Entra group or user that administers the server through Entra sign-in: { object_id, name, type }. Needs active_directory_auth_enabled. Null for none (set it once the group exists)."
  type = object({
    object_id = string
    name      = string
    type      = optional(string, "Group")
  })
  default = null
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

  # A new server (administrator_login set) needs a password. With a version set, the provider then requires
  # administrator_password as well, so a missing password fails the plan instead of the apply half way through.
  validation {
    condition     = var.administrator_login == null || var.administrator_password_version != null
    error_message = "administrator_login is set (a new server) but administrator_password_version is not: set it (e.g. 1) and provide the password through TF_VAR_postgresql_administrator_password."
  }
}

variable "password_auth_enabled" {
  description = "Allow sign-in with the admin password. Turn it off only after Entra sign-in works (active_directory_auth_enabled, plus an Entra administrator on the server, which this module does not add yet)."
  type        = bool
  default     = true
}

variable "active_directory_auth_enabled" {
  description = "Allow sign-in with Entra ID, so people and apps use their own identity instead of the shared admin password. Needs tenant_id."
  type        = bool
  default     = false

  validation {
    condition     = var.password_auth_enabled || var.active_directory_auth_enabled
    error_message = "At least one sign-in method must stay on: password_auth_enabled or active_directory_auth_enabled."
  }
}

variable "tenant_id" {
  description = "Entra tenant that signs people in. Required when active_directory_auth_enabled is true; ignored otherwise."
  type        = string
  default     = null

  validation {
    condition     = !var.active_directory_auth_enabled || var.tenant_id != null
    error_message = "tenant_id is required when active_directory_auth_enabled is true."
  }
}

variable "databases" {
  description = "Databases to create, by name. Charset and collation are fixed at creation."
  type = map(object({
    charset   = optional(string, "UTF8")
    collation = optional(string, "en_US.utf8")
  }))
  default = {}
}

variable "server_parameters" {
  description = "Server parameters by name, e.g. { \"azure.extensions\" = \"BTREE_GIST\" }. Values are strings, as Azure stores them."
  type        = map(string)
  default     = {}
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
