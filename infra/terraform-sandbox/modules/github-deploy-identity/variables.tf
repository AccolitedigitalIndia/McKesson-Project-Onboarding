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
  description = <<-EOT
    GitHub repository whose workflows may act as the identity, written exactly as it appears in GitHub's OIDC
    subject claim: <owner>@<owner id>/<name>@<repo id> when the repository uses immutable subjects (this one does),
    else <owner>/<name>. Entra ID matches the subject character for character, so the wrong form fails sign-in with
    AADSTS700213. Check with: gh api repos/<owner>/<name>/actions/oidc/customization/sub (sub_claim_prefix).
  EOT
  type        = string

  validation {
    condition = can(regex(
      "^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+|[A-Za-z0-9_.-]+@[0-9]+/[A-Za-z0-9_.-]+@[0-9]+)$",
      var.repository
    ))
    error_message = "repository must be <owner>@<owner id>/<name>@<repo id> (immutable subjects, e.g. AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083) or <owner>/<name>; both ids or neither."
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
