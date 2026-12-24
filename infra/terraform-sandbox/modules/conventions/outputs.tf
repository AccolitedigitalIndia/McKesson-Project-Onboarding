output "environment" {
  description = "Short environment name (dev, qa, ...)."
  value       = var.environment
}

output "prefix" {
  description = "<workload>-<env>, for names this module does not list yet."
  value       = local.prefix
}

output "names" {
  description = "Resource names by key. name_overrides win over the computed defaults."
  value       = local.names

  precondition {
    condition     = length(setsubtract(keys(var.name_overrides), keys(local.default_names))) == 0
    error_message = "name_overrides has unknown keys: ${join(", ", setsubtract(keys(var.name_overrides), keys(local.default_names)))}. Valid keys: ${join(", ", keys(local.default_names))}."
  }

  precondition {
    condition     = can(regex("^[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]$", local.names.key_vault))
    error_message = "Key Vault name \"${local.names.key_vault}\" must be 3-24 letters, digits or hyphens, start with a letter and not end with a hyphen."
  }

  precondition {
    condition     = can(regex("^[a-z0-9]{5,50}$", local.names.container_registry))
    error_message = "Container registry name \"${local.names.container_registry}\" must be 5-50 lowercase letters or digits."
  }

  precondition {
    condition     = can(regex("^[a-z0-9]{3,24}$", local.names.storage_archive))
    error_message = "Storage account name \"${local.names.storage_archive}\" must be 3-24 lowercase letters or digits."
  }
}

output "tags" {
  description = "Standard tags for every resource: the environment's tags plus ManagedBy and Repo."
  value       = local.tags
}

output "subnet_name_format" {
  description = "format() pattern for subnet names: format(this, \"aks-frontend\") = snet-aks-frontend-<env>."
  value       = "snet-%s-${var.environment}"
}

output "nsg_name_format" {
  description = "format() pattern for network security group names: format(this, \"aks\") = nsg-aks-<env>."
  value       = "nsg-%s-${var.environment}"
}

output "identity_name_format" {
  description = "format() pattern for managed identity names: format(this, \"bff-customer\") = id-bff-customer-<env>."
  value       = "id-%s-${var.environment}"
}

output "private_endpoint_name_format" {
  description = "format() pattern for private endpoint names: format(this, \"kv\") = pep-kv-<workload>-<env>."
  value       = "pep-%s-${local.prefix}"
}

output "route_table_name_format" {
  description = "format() pattern for route table names: format(this, \"aks-frontend\") = rt-aks-frontend-<env>."
  value       = "rt-%s-${var.environment}"
}
