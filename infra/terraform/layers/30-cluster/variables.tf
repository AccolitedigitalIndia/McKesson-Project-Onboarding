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

# Set in common.tfvars for every layer; not used by this one.
# tflint-ignore: terraform_unused_declarations
variable "import_existing" {
  description = "Adopt resources that already exist in Azure (dev) through the import blocks in imports.tf. Off for an environment Terraform builds from scratch (QA)."
  type        = bool
  default     = false
}

# Set in common.tfvars for every layer; not used by this one.
# tflint-ignore: terraform_unused_declarations
variable "diagnostics_enabled" {
  description = "Create diagnostic settings that send each resource's logs to Log Analytics."
  type        = bool
  default     = true
}

variable "ingress_public_ip_enabled" {
  description = "A static public IP for the cluster's ingress (created in 10-foundation, attached in 30-cluster)."
  type        = bool
  default     = true
}

# 30-cluster inputs (envs/<env>/cluster.tfvars).

variable "cluster" {
  description = "Cluster settings. Meaning of each field: modules/aks/variables.tf."
  type = object({
    kubernetes_version        = optional(string)
    sku_tier                  = optional(string, "Free")
    automatic_upgrade_channel = optional(string)
    node_os_upgrade_channel   = optional(string, "NodeImage")
    system_pool = object({
      vm_size         = string
      min_count       = number
      max_count       = number
      os_disk_size_gb = optional(number, 128)
      max_pods        = optional(number, 110)
    })
    user_pool = optional(object({
      vm_size         = string
      min_count       = number
      max_count       = number
      os_disk_size_gb = optional(number, 128)
      max_pods        = optional(number, 110)
    }))
    pod_cidr                          = optional(string, "10.244.0.0/16")
    service_cidr                      = optional(string, "10.0.0.0/16")
    dns_service_ip                    = optional(string, "10.0.0.10")
    key_vault_secret_rotation_enabled = optional(bool, false)
  })
}

variable "cluster_access" {
  description = "Entra groups that may use the cluster, by label: { principal_id = group object ID, role = e.g. \"Azure Kubernetes Service RBAC Cluster Admin\" or \"Azure Kubernetes Service RBAC Writer\" }. Local accounts are off, so without an entry nobody can use the cluster."
  type = map(object({
    principal_id = string
    role         = string
  }))

  validation {
    condition     = length(var.cluster_access) > 0
    error_message = "cluster_access is empty: add at least one Entra group (its object ID) in envs/<env>/cluster.tfvars, or nobody can use the cluster."
  }
}

# 30-cluster inputs (envs/<env>/workloads.tfvars).

variable "workloads" {
  description = <<-EOT
    The apps that run in the cluster, by app name. Each gets a managed identity id-<app>-<env> that its
    Kubernetes service account may act as, with only these permissions:
      key_vault           "secrets_user": read secrets from the environment's Key Vault; "secrets_officer": also write them
                          (only the secrets-writer Job that makes service keys, infra/devops/jobs/case-service-secrets.yaml)
      storage_containers  container name => "blob_contributor" or "blob_reader", on the storage account
  EOT
  type = map(object({
    namespace          = string
    service_account    = string
    key_vault          = optional(string)
    storage_containers = optional(map(string), {})
  }))
  default = {}

  validation {
    condition     = alltrue([for w in values(var.workloads) : w.namespace != "REPLACE-ME" && w.service_account != "REPLACE-ME"])
    error_message = "A workload still has namespace or service_account REPLACE-ME: set them to the Helm release's values."
  }

  validation {
    condition     = alltrue([for w in values(var.workloads) : w.key_vault == null || contains(["secrets_user", "secrets_officer"], w.key_vault)])
    error_message = "workloads[*].key_vault must be \"secrets_user\", \"secrets_officer\" or left out."
  }

  validation {
    condition     = alltrue(flatten([for w in values(var.workloads) : [for r in values(w.storage_containers) : contains(["blob_contributor", "blob_reader"], r)]]))
    error_message = "workloads[*].storage_containers values must be \"blob_contributor\" or \"blob_reader\"."
  }
}

# 30-cluster input (envs/<env>/cluster.tfvars).

variable "github_deploy" {
  description = <<-EOT
    The identity GitHub Actions deploys this environment as (id-github-deploy-<env>, modules/github-deploy-identity).
    null = none. Otherwise:
      repository  whose workflows may act as it, as in GitHub's OIDC subject: "<owner>@<id>/<name>@<id>" with
                  immutable subjects (this repository), else "<owner>/<name>"
      refs        git refs whose runs may (federated credentials), e.g. ["refs/heads/dev"]; must match ALLOWED_REF
                  in infra/devops/environments/<env>.conf
      namespace   the only Kubernetes namespace it may change (the Helm release's)
      postgresql_admin  true makes it a Microsoft Entra administrator of the environment's PostgreSQL server, so the
                  pipeline can run infra/devops/jobs/temporal-db-setup.yaml (Temporal's role and databases; the
                  server has no public access). An administrator can create roles and databases: leave it false
                  where nothing needs that. Default false.
  EOT
  type = object({
    repository       = string
    refs             = list(string)
    namespace        = string
    postgresql_admin = optional(bool, false)
  })
  default = null
}
