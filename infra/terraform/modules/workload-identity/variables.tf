variable "name" {
  description = "Identity name (id-<app>-<env>)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the identity."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "tags" {
  description = "Tags for the identity."
  type        = map(string)
}

variable "oidc_issuer_url" {
  description = "The cluster's OIDC issuer."
  type        = string
}

variable "namespace" {
  description = "Kubernetes namespace of the app's service account."
  type        = string
}

variable "service_account" {
  description = "Kubernetes service account name (the Helm chart's serviceAccountName)."
  type        = string
}

variable "role_assignments" {
  description = "Role assignments for the identity, by label: { scope = resource ID, role = built-in role name }."
  type = map(object({
    scope = string
    role  = string
  }))
  default = {}
}
