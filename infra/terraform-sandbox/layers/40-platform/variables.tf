# Shared inputs: every environment layer declares these, and envs/<env>/common.tfvars sets them.

variable "environment" {
  description = "Short environment name (sandbox, dev, qa)."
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
  description = "Exact names for resources that must not follow the naming rule. See modules/conventions."
  type        = map(string)
  default     = {}
}

variable "resource_group_name" {
  description = "The environment's resource group. Created by hand, never managed here: Terraform only looks it up."
  type        = string
}

variable "diagnostics_enabled" {
  description = "Create diagnostic settings that send each resource's logs to Log Analytics."
  type        = bool
  default     = true
}

variable "ingress_public_ip_enabled" {
  description = "A static public IP for the cluster's ingress (created in 40-platform, attached in 50-cluster)."
  type        = bool
  default     = true
}

# 40-platform inputs (envs/<env>/platform.tfvars).

variable "ingress_dns_label" {
  description = "Optional Azure DNS label for the ingress IP: <label>.<region>.cloudapp.azure.com. It gives the ingress a real name without the domain's owner, e.g. for a Front Door origin that must present a valid certificate before custom host names exist. Unique per region. Null for none."
  type        = string
  default     = null

  validation {
    condition     = var.ingress_dns_label == null || can(regex("^[a-z][a-z0-9-]{1,61}[a-z0-9]$", var.ingress_dns_label))
    error_message = "ingress_dns_label: lower case letters, digits and hyphens, starting with a letter, 3 to 63 characters."
  }
}

variable "log_analytics_retention_in_days" {
  description = "Log retention in days (30 to 730). Longer retention costs more; prod needs a retention agreed with compliance."
  type        = number
  default     = 30
}

variable "log_analytics_daily_quota_gb" {
  description = "Daily ingestion cap in GB. -1 means no cap."
  type        = number
  default     = -1
}

variable "alert_emails" {
  description = "Who is e-mailed when an alert fires, by label => address. Empty = no action group (and no alert e-mails)."
  type        = map(string)
  default     = {}
}

variable "key_vault_purge_protection_enabled" {
  description = "Purge protection on the Key Vault. Cannot be turned off once on, and keeps a deleted vault's name taken for the retention period. Off for the disposable sandbox, on everywhere else."
  type        = bool
}

variable "key_vault_soft_delete_retention_days" {
  description = "Soft-delete retention for the Key Vault (7 to 90 days). Fixed once the vault exists."
  type        = number
  default     = 90
}

variable "key_vault_allowed_ip_ranges" {
  description = "Public IPs allowed through the Key Vault firewall, as CIDR (x.x.x.x/32): the team's office/VPN egress addresses, so the portal works. The apps use the private endpoint and need none. Change by pull request, never in the portal."
  type        = list(string)
  default     = []
}

variable "container_registry_sku" {
  description = "Registry SKU: Basic, Standard or Premium (Premium is needed for private endpoints and geo-replication)."
  type        = string
  default     = "Standard"
}

variable "jump_host" {
  description = <<-EOT
    The cloud team's access path (jump VM + Bastion), or null for none. Needs the "jump" subnet (and "bastion" for
    Basic or Standard) in 30-network. Fields:
      admin_public_key     SSH public key (ssh-keygen -t ed25519); the private key stays with the team
      vm_size              default Standard_B2s
      bastion_sku          Developer (free, no subnet), Basic or Standard (need the "bastion" subnet)
      nat_gateway_enabled  outbound-only internet for the jump subnet (needed: new subnets have no default outbound)
  EOT
  type = object({
    admin_public_key    = string
    vm_size             = optional(string, "Standard_B2s")
    bastion_sku         = optional(string, "Developer")
    nat_gateway_enabled = optional(bool, true)
  })
  default = null

  validation {
    condition     = var.jump_host == null || can(regex("^ssh-(ed25519|rsa) ", var.jump_host.admin_public_key))
    error_message = "jump_host.admin_public_key must be an SSH public key (starts with ssh-ed25519 or ssh-rsa). Generate one: ssh-keygen -t ed25519 -f jump_sandbox, then paste the .pub file's content."
  }
}

variable "shared_postgresql" {
  description = "The shared PostgreSQL server this environment connects to (created by 10-shared-data, scope nonprod): its name and resource group."
  type = object({
    server_name         = string
    resource_group_name = string
  })
}

variable "storage_archive" {
  description = "The environment's storage account. Meaning of each field: modules/storage-account/variables.tf. The apps and people reach it through the private endpoint; allowed_ip_ranges are public IPs for portal access (bare IPs, no /32)."
  type = object({
    replication_type                  = optional(string, "LRS")
    shared_access_key_enabled         = optional(bool, false)
    infrastructure_encryption_enabled = optional(bool, true)
    blob_soft_delete_days             = optional(number, 14)
    network_bypass                    = optional(list(string), ["AzureServices"])
    allowed_ip_ranges                 = optional(list(string), [])
    containers                        = optional(list(string), [])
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
    error_message = "communication.data_location must be one of Azure's data locations (e.g. \"United States\", \"India\"). It is fixed at creation: decide it before the first apply."
  }
}
