output "environment" {
  description = "Short environment name."
  value       = module.conventions.environment
}

output "location" {
  description = "Azure region."
  value       = var.location
}

output "names" {
  description = "Resource names for this environment."
  value       = module.conventions.names
}

output "tags" {
  description = "Standard tags for this environment."
  value       = module.conventions.tags
}

# For the Helm values.

output "cluster_name" {
  description = "AKS cluster name (az aks get-credentials -n <this>)."
  value       = module.aks.name
}

output "oidc_issuer_url" {
  description = "The cluster's OIDC issuer."
  value       = module.aks.oidc_issuer_url
}

output "workload_identity_client_ids" {
  description = "Client ID per app, for the Helm chart's keyVault.workloadIdentityClientId."
  value       = { for app, m in module.workload_identity : app => m.client_id }
}
