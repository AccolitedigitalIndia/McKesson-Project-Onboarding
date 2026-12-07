variable "name" {
  description = "Identity name (id-github-deploy-<env>)."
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

variable "repository" {
  description = "GitHub repository whose workflows may act as the identity, as <owner>/<name>."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.repository))
    error_message = "repository must be <owner>/<name>, e.g. AccolitedigitalIndia/McKesson-Project-Onboarding."
  }
}

variable "refs" {
  description = "Git refs whose workflow runs may act as the identity, e.g. [\"refs/heads/dev\"]. One federated credential each."
  type        = list(string)

  validation {
    condition     = length(var.refs) > 0 && alltrue([for r in var.refs : can(regex("^refs/(heads|tags)/[A-Za-z0-9_./-]+$", r))])
    error_message = "refs must be non-empty, and each a full ref such as refs/heads/dev or refs/tags/v1.0 (no wildcards: Entra ID matches the subject exactly)."
  }
}

variable "container_registry_id" {
  description = "The environment's container registry (gets Container Registry Repository Writer)."
  type        = string
}

variable "cluster_id" {
  description = "The environment's AKS cluster (gets Cluster User Role, and RBAC Admin on the namespace)."
  type        = string
}

variable "namespace" {
  description = "Kubernetes namespace the Helm release deploys into: the only one the identity may change."
  type        = string
}
