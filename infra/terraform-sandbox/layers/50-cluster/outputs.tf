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

# For GitHub (Settings > Secrets and variables > Actions > Variables). Not secrets: IDs only.

output "github_deploy_variables" {
  description = "The repository variables .github/workflows/deploy.yml reads for this environment (null when github_deploy is not set). DEPLOY_<ENV>_ENABLED=true is set by hand, last."
  value = var.github_deploy == null ? null : {
    AZURE_TENANT_ID                                     = data.azurerm_client_config.current.tenant_id
    ("AZURE_SUBSCRIPTION_ID_${upper(var.environment)}") = data.azurerm_client_config.current.subscription_id
    ("DEPLOY_CLIENT_ID_${upper(var.environment)}")      = module.github_deploy[0].client_id
  }
}
