# 50-cluster: the AKS cluster and one workload identity per app in envs/<env>/workloads.tfvars.
# Applied last: it looks up the subnets (30-network) and the Key Vault, registry, Log Analytics, ingress IP and
# storage account (40-platform) by name.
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

# From 30-network and 40-platform.

data "azurerm_subnet" "aks_frontend" {
  name                 = format(module.conventions.subnet_name_format, "aks-frontend")
  virtual_network_name = local.names.virtual_network
  resource_group_name  = data.azurerm_resource_group.this.name
}

data "azurerm_subnet" "aks_backend" {
  name                 = format(module.conventions.subnet_name_format, "aks-backend")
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

# One cluster, two node pools in two subnets. The frontend pool is the system pool, so it also runs the
# cluster's own components; internet-facing apps select it with the label tier=frontend, internal-only apps
# select the backend pool with tier=backend (the Helm charts need a nodeSelector for it).
module "aks" {
  source = "../../modules/aks"

  name                      = local.names.kubernetes_cluster
  identity_name             = format(module.conventions.identity_name_format, "aks")
  data_collection_rule_name = local.names.data_collection_rule
  resource_group_name       = data.azurerm_resource_group.this.name
  location                  = var.location
  tags                      = local.tags
  tenant_id                 = data.azurerm_client_config.current.tenant_id

  ingress_public_ip_enabled  = var.ingress_public_ip_enabled
  ingress_public_ip_id       = var.ingress_public_ip_enabled ? data.azurerm_public_ip.ingress[0].id : null
  container_registry_id      = data.azurerm_container_registry.this.id
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.this.id
  diagnostics_enabled        = var.diagnostics_enabled

  kubernetes_version                = var.cluster.kubernetes_version
  sku_tier                          = var.cluster.sku_tier
  node_resource_group_name          = var.cluster.node_resource_group_name
  automatic_upgrade_channel         = var.cluster.automatic_upgrade_channel
  node_os_upgrade_channel           = var.cluster.node_os_upgrade_channel
  pod_cidr                          = var.cluster.pod_cidr
  service_cidr                      = var.cluster.service_cidr
  dns_service_ip                    = var.cluster.dns_service_ip
  key_vault_secret_rotation_enabled = var.cluster.key_vault_secret_rotation_enabled
  api_server_authorized_ip_ranges   = var.cluster.api_server_authorized_ip_ranges
  azure_policy_enabled              = var.cluster.azure_policy_enabled
  image_cleaner_enabled             = var.cluster.image_cleaner_enabled
  image_cleaner_interval_hours      = var.cluster.image_cleaner_interval_hours
  default_nginx_controller          = var.cluster.default_nginx_controller

  system_pool = {
    name            = "frontend"
    subnet_id       = data.azurerm_subnet.aks_frontend.id
    vm_size         = var.cluster.frontend_pool.vm_size
    min_count       = var.cluster.frontend_pool.min_count
    max_count       = var.cluster.frontend_pool.max_count
    os_disk_size_gb = var.cluster.frontend_pool.os_disk_size_gb
    max_pods        = var.cluster.frontend_pool.max_pods
    zones           = var.cluster.frontend_pool.zones
    labels          = { tier = "frontend" }
  }

  user_pools = {
    backend = {
      name            = "backend"
      subnet_id       = data.azurerm_subnet.aks_backend.id
      vm_size         = var.cluster.backend_pool.vm_size
      min_count       = var.cluster.backend_pool.min_count
      max_count       = var.cluster.backend_pool.max_count
      os_disk_size_gb = var.cluster.backend_pool.os_disk_size_gb
      max_pods        = var.cluster.backend_pool.max_pods
      zones           = var.cluster.backend_pool.zones
      labels          = { tier = "backend" }
      taints          = var.cluster.backend_pool.taints
    }
  }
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

# Alerts on the cluster's nodes. Created only when alerts_enabled (needs the action group from 40-platform,
# which exists once alert_emails is set there).
data "azurerm_monitor_action_group" "this" {
  count = var.alerts_enabled ? 1 : 0

  name                = local.names.action_group
  resource_group_name = data.azurerm_resource_group.this.name
}

locals {
  node_alerts = var.alerts_enabled ? {
    cpu    = { metric = "node_cpu_usage_percentage", threshold = 85 }
    memory = { metric = "node_memory_working_set_percentage", threshold = 85 }
    disk   = { metric = "node_disk_usage_percentage", threshold = 85 }
  } : {}
}

resource "azurerm_monitor_metric_alert" "nodes" {
  for_each = local.node_alerts

  name                = "alert-${local.names.kubernetes_cluster}-${each.key}"
  resource_group_name = data.azurerm_resource_group.this.name
  scopes              = [module.aks.id]
  description         = "${each.value.metric} above ${each.value.threshold}% on ${local.names.kubernetes_cluster}"
  severity            = 2
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = local.tags

  criteria {
    metric_namespace = "Microsoft.ContainerService/managedClusters"
    metric_name      = each.value.metric
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = each.value.threshold
  }

  action {
    action_group_id = data.azurerm_monitor_action_group.this[0].id
  }
}
