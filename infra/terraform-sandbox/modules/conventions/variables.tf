variable "environment" {
  description = "Short environment or scope name used inside resource names, e.g. sandbox, dev, qa or nonprod."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,9}$", var.environment))
    error_message = "environment must be 2-10 lowercase letters or digits, starting with a letter (e.g. sandbox, dev, qa, nonprod, prod)."
  }
}

variable "workload" {
  description = "Workload token used in resource names."
  type        = string
  default     = "mckesson-onboarding"

  validation {
    condition     = can(regex("^[a-z0-9]+(-[a-z0-9]+)*$", var.workload))
    error_message = "workload must be lowercase letters, digits and single hyphens."
  }
}

variable "workload_short" {
  description = "Shorter workload token for resources with tight name limits (Key Vault: 24 characters, storage: 24)."
  type        = string
  default     = "mckesson-onb"

  validation {
    condition     = can(regex("^[a-z0-9]+(-[a-z0-9]+)*$", var.workload_short))
    error_message = "workload_short must be lowercase letters, digits and single hyphens."
  }
}

variable "tags" {
  description = "The environment's standard tags (from envs/<env>/common.tfvars). ManagedBy and Repo are added by this module."
  type        = map(string)

  validation {
    condition     = alltrue([for k in ["Client", "Project", "Environment", "TicketID", "BillingType"] : trimspace(lookup(var.tags, k, "")) != ""])
    error_message = "tags must include non-empty Client, Project, Environment, TicketID and BillingType (fill them in envs/<env>/common.tfvars)."
  }
}

variable "repository" {
  description = "Source repository, written to the Repo tag."
  type        = string
  default     = "AccolitedigitalIndia/McKesson-Project-Onboarding"
}

variable "name_overrides" {
  description = "Exact names for resources that already exist with a non-standard name (e.g. dev's imported resources). Keys are the keys of the names output."
  type        = map(string)
  default     = {}
}
