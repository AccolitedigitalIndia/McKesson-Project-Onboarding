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

# Set in common.tfvars for every layer; not used by this one.
# tflint-ignore: terraform_unused_declarations
variable "diagnostics_enabled" {
  description = "Not used here (set in common.tfvars for every layer)."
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

# 30-network inputs (envs/<env>/network.tfvars).

variable "address_space" {
  description = "VNet address ranges. Must not overlap the other environments' VNets."
  type        = list(string)
}

variable "subnets" {
  description = "Subnets by purpose. Shape and meaning: modules/network, variable subnets. Required: aks-frontend, aks-backend, data, private-endpoints; jump when jump_host is set."
  type        = any

  validation {
    condition     = alltrue([for k in ["aks-frontend", "aks-backend", "data", "private-endpoints"] : contains(keys(var.subnets), k)])
    error_message = "subnets needs aks-frontend, aks-backend, data and private-endpoints: 40-platform and 50-cluster look them up by those names."
  }
}
