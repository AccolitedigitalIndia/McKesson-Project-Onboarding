variable "environment" {
  description = "The scope's short name: nonprod for the shared non-prod resources."
  type        = string
}

# Set in common.tfvars for every layer; not used by this one.
# tflint-ignore: terraform_unused_declarations
variable "location" {
  description = "Not used here: Front Door is a global service."
  type        = string
  default     = null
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
  description = "The shared edge resource group. Created by hand, never managed here."
  type        = string
}

variable "diagnostics_enabled" {
  description = "Send Front Door and WAF logs to Log Analytics."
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

# 20-edge inputs (envs/<env>/edge.tfvars).

variable "log_analytics" {
  description = "The shared workspace Front Door logs to (created by 10-shared-data)."
  type = object({
    workspace_name      = string
    resource_group_name = string
  })
}

variable "front_door" {
  description = "Front Door settings. enabled = false creates nothing. Meaning of the rest: modules/front-door/variables.tf."
  type = object({
    enabled  = optional(bool, false)
    sku_name = optional(string, "Standard_AzureFrontDoor")
    waf_mode = optional(string, "Detection")

    rate_limit_per_minute = optional(number) # null = no rate limit rule
    sites = optional(map(object({
      hostname           = optional(string)
      origin_host_name   = string
      origin_host_header = optional(string)
      health_probe_path  = optional(string, "/")
      private_link = optional(object({
        target_id       = string
        location        = string
        request_message = optional(string, "Front Door")
        target_type     = optional(string)
      }))
    })), {})
  })
  default = {}
}
