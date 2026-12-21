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

# Set in common.tfvars for every layer; not used by this one.
# tflint-ignore: terraform_unused_declarations
variable "ingress_public_ip_enabled" {
  description = "A static public IP for the cluster's ingress (created in 10-foundation, attached in 30-cluster)."
  type        = bool
  default     = true
}

# 20-data inputs (envs/<env>/data.tfvars).

variable "postgresql" {
  description = "PostgreSQL flexible server settings. Meaning of each field: modules/postgresql-flexible/variables.tf."
  type = object({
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
    administrator_login            = optional(string)
    administrator_password_version = optional(number)
    password_auth_enabled          = optional(bool, true)
    active_directory_auth_enabled  = optional(bool, false)
    allowed_extensions             = optional(list(string))
    databases = optional(map(object({
      charset   = optional(string, "UTF8")
      collation = optional(string, "en_US.utf8")
    })), {})
  })
}

variable "postgresql_administrator_password" {
  description = "PostgreSQL admin password for a new server. Set through TF_VAR_postgresql_administrator_password, never in a file. Write-only: never stored in state. Leave unset on dev (imported)."
  type        = string
  default     = null
  sensitive   = true
  ephemeral   = true
}

variable "storage_archive" {
  description = "The storage account (dev: stmckessondev01). Meaning of each field: modules/storage-account/variables.tf. allowed_subnets are subnet purposes in this VNet (aks, ...)."
  type = object({
    replication_type          = optional(string, "LRS")
    shared_access_key_enabled = optional(bool, false)
    network_bypass            = optional(list(string), ["AzureServices"])
    allowed_ip_ranges         = optional(list(string), [])
    allowed_subnets           = optional(list(string), [])
    containers                = optional(list(string), [])
    soft_delete_days          = optional(number, 0)
    lifecycle_rules = optional(list(object({
      name              = string
      prefix            = string
      cold_after_days   = number
      cold_tier         = optional(string, "cold")
      delete_after_days = optional(number, 0)
    })), [])
  })
}

variable "communication" {
  description = "Azure Communication Services: data_location (fixed at creation) and whether to create the email service and Azure-managed domain."
  type = object({
    data_location = string
    email_enabled = optional(bool, true)
  })

  validation {
    condition = contains([
      "Africa", "Asia Pacific", "Australia", "Brazil", "Canada", "Europe", "France", "Germany", "India", "Japan",
      "Korea", "Norway", "Switzerland", "UAE", "UK", "United States",
    ], var.communication.data_location)
    error_message = "communication.data_location must be one of Azure's data locations (e.g. \"Asia Pacific\", \"India\"). It is fixed at creation: decide it before the first apply."
  }
}
