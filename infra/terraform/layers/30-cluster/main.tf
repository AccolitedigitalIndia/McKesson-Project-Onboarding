# 30-cluster: the AKS cluster and one workload identity per app in envs/<env>/workloads.tfvars.
# Applied last: it looks up the subnet, Key Vault, registry, Log Analytics and ingress IP (10-foundation)
# and the storage account (20-data) by name.
#
# Nothing is imported here. QA's cluster is new. Dev's cluster is rebuilt next to the current one under its
# own name (name_overrides.kubernetes_cluster), then traffic moves over; the current cluster is not managed
# by Terraform and is removed by hand after the cutover.

module "conventions" {
  source = "../../modules/conventions"

  environment    = var.environment
  tags           = var.tags
  name_overrides = var.name_overrides
}

data "azurerm_client_config" "current" {}

data "azurerm_resource_group" "this" {
  name = var.resource_group_name
}

locals {
  names = module.conventions.names
  tags  = module.conventions.tags

  role_names = {
    secrets_user     = "Key Vault Secrets User"
    secrets_officer  = "Key Vault Secrets Officer"
    blob_contributor = "Storage Blob Data Contributor"
    blob_reader      = "Storage Blob Data Reader"
  }

  storage_needed = anytrue([for w in values(var.workloads) : length(w.storage_containers) > 0])
}

# From 10-foundation and 20-data.

data "azurerm_subnet" "aks" {
  name                 = format(module.conventions.subnet_name_format, "aks")
  virtual_network_name = local.names.virtual_network
  resource_group_name  = data.azurerm_resource_group.this.name
}

data "azurerm_key_vault" "this" {
  name                = local.names.key_vault
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_container_registry" "this" {
  name                = local.names.container_registry
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_log_analytics_workspace" "this" {
  name                = local.names.log_analytics
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_public_ip" "ingress" {
  count = var.ingress_public_ip_enabled ? 1 : 0

  name                = local.names.ingress_public_ip
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_storage_account" "archive" {
  count = local.storage_needed ? 1 : 0

  name                = local.names.storage_archive
  resource_group_name = data.azurerm_resource_group.this.name
}

module "aks" {
  source = "../../modules/aks"

  name                      = local.names.kubernetes_cluster
  identity_name             = format(module.conventions.identity_name_format, "aks")
  data_collection_rule_name = local.names.data_collection_rule
  resource_group_name       = data.azurerm_resource_group.this.name
  location                  = var.location
  tags                      = local.tags
  tenant_id                 = data.azurerm_client_config.current.tenant_id

  subnet_id                  = data.azurerm_subnet.aks.id
  ingress_public_ip_enabled  = var.ingress_public_ip_enabled
  ingress_public_ip_id       = var.ingress_public_ip_enabled ? data.azurerm_public_ip.ingress[0].id : null
  container_registry_id      = data.azurerm_container_registry.this.id
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.this.id

  kubernetes_version                = var.cluster.kubernetes_version
  sku_tier                          = var.cluster.sku_tier
  automatic_upgrade_channel         = var.cluster.automatic_upgrade_channel
  node_os_upgrade_channel           = var.cluster.node_os_upgrade_channel
  system_pool                       = var.cluster.system_pool
  user_pool                         = var.cluster.user_pool
  pod_cidr                          = var.cluster.pod_cidr
  service_cidr                      = var.cluster.service_cidr
  dns_service_ip                    = var.cluster.dns_service_ip
  key_vault_secret_rotation_enabled = var.cluster.key_vault_secret_rotation_enabled

  cluster_access = var.cluster_access
}

module "workload_identity" {
  source   = "../../modules/workload-identity"
  for_each = var.workloads

  name                = format(module.conventions.identity_name_format, each.key)
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags
  oidc_issuer_url     = module.aks.oidc_issuer_url
  namespace           = each.value.namespace
  service_account     = each.value.service_account

  role_assignments = merge(
    {
      for role in compact([each.value.key_vault]) : "key-vault" => {
        scope = data.azurerm_key_vault.this.id
        role  = local.role_names[role]
      }
    },
    {
      for container, role in each.value.storage_containers : "storage-${container}" => {
        scope = "${data.azurerm_storage_account.archive[0].id}/blobServices/default/containers/${container}"
        role  = local.role_names[role]
      }
    },
  )
}

module "github_deploy" {
  source = "../../modules/github-deploy-identity"
  count  = var.github_deploy == null ? 0 : 1

  name                = format(module.conventions.identity_name_format, "github-deploy")
  resource_group_name = data.azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags

  repository            = var.github_deploy.repository
  refs                  = var.github_deploy.refs
  container_registry_id = data.azurerm_container_registry.this.id
  cluster_id            = module.aks.id
  namespace             = var.github_deploy.namespace
}

# The deploy identity as a PostgreSQL administrator (Microsoft Entra), so the pipeline can create Temporal's role and
# databases from inside the cluster (infra/devops/scripts/temporal-db.sh). Its sign-in name is the identity's name:
# TEMPORAL_DB_ADMIN in infra/devops/environments/<env>.conf. The server comes from 20-data.
data "azurerm_postgresql_flexible_server" "this" {
  count = try(var.github_deploy.postgresql_admin, false) ? 1 : 0

  name                = local.names.postgresql
  resource_group_name = data.azurerm_resource_group.this.name
}

resource "azurerm_postgresql_flexible_server_active_directory_administrator" "github_deploy" {
  count = try(var.github_deploy.postgresql_admin, false) ? 1 : 0

  server_name         = data.azurerm_postgresql_flexible_server.this[0].name
  resource_group_name = data.azurerm_resource_group.this.name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  object_id           = module.github_deploy[0].principal_id
  principal_name      = format(module.conventions.identity_name_format, "github-deploy")
  principal_type      = "ServicePrincipal"
}
