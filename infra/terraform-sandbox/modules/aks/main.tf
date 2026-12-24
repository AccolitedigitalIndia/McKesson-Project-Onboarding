# An AKS cluster with its own user-assigned identity, Entra ID RBAC and workload identity, the Key Vault CSI
# driver, Web App Routing (managed nginx) and Container Insights.
#
# Node pools are split by exposure, each in its own subnet:
#   system_pool  runs the cluster's system components and the internet-facing apps (frontend subnet)
#   user_pools   the internal-only apps (backend subnet), selected by the node label set on each pool
# One cluster, so the control plane, ingress and identities are shared; the separation is at the node and subnet
# level. Pods choose a pool with a nodeSelector on the pool's label (the Helm charts need it). NetworkPolicy
# (Calico) is what controls pod-to-pod traffic: the subnet NSGs see node addresses, not pod addresses.

locals {
  subnet_ids = distinct(concat([var.system_pool.subnet_id], [for p in values(var.user_pools) : p.subnet_id]))
}

resource "azurerm_user_assigned_identity" "cluster" {
  name                = var.identity_name
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

# The cluster manages load balancers and NICs in our subnet, and the ingress uses our static IP: both need
# Network Contributor, granted before the cluster exists.
resource "azurerm_role_assignment" "cluster_subnet" {
  for_each = toset(local.subnet_ids)

  scope                = each.value
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "cluster_ingress_ip" {
  count = var.ingress_public_ip_enabled ? 1 : 0

  scope                = var.ingress_public_ip_id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_kubernetes_cluster" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  dns_prefix          = var.name
  kubernetes_version  = var.kubernetes_version
  sku_tier            = var.sku_tier

  node_resource_group = var.node_resource_group_name
  tags                = var.tags

  local_account_disabled    = true
  oidc_issuer_enabled       = true
  workload_identity_enabled = true

  automatic_upgrade_channel = var.automatic_upgrade_channel
  node_os_upgrade_channel   = var.node_os_upgrade_channel

  # Azure Policy for Kubernetes (Gatekeeper): reports pods against the policies assigned to the cluster's scope.
  azure_policy_enabled = var.azure_policy_enabled

  # Removes unused, vulnerable images from the nodes on this interval.
  image_cleaner_enabled        = var.image_cleaner_enabled
  image_cleaner_interval_hours = var.image_cleaner_enabled ? var.image_cleaner_interval_hours : null

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }

  # Node pools are declared here, not provisioned automatically (node auto-provisioning off).
  node_provisioning_profile {
    mode = "Manual"
  }

  # Restrict who can reach the API server by IP. Empty = no restriction (Entra ID RBAC still applies).
  dynamic "api_server_access_profile" {
    for_each = length(var.api_server_authorized_ip_ranges) == 0 ? [] : [1]
    content {
      authorized_ip_ranges = var.api_server_authorized_ip_ranges
    }
  }

  default_node_pool {
    name                        = var.system_pool.name
    vm_size                     = var.system_pool.vm_size
    vnet_subnet_id              = var.system_pool.subnet_id
    zones                       = var.system_pool.zones
    node_labels                 = var.system_pool.labels
    auto_scaling_enabled        = true
    min_count                   = var.system_pool.min_count
    max_count                   = var.system_pool.max_count
    os_disk_size_gb             = var.system_pool.os_disk_size_gb
    max_pods                    = var.system_pool.max_pods
    temporary_name_for_rotation = "systemtmp"
    tags                        = var.tags

    upgrade_settings {
      max_surge = "10%"
    }
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_policy      = "calico"
    network_data_plane  = "azure"
    load_balancer_sku   = "standard"
    outbound_type       = "loadBalancer"
    pod_cidr            = var.pod_cidr
    service_cidr        = var.service_cidr
    dns_service_ip      = var.dns_service_ip
  }

  azure_active_directory_role_based_access_control {
    tenant_id          = var.tenant_id
    azure_rbac_enabled = true
  }

  key_vault_secrets_provider {
    secret_rotation_enabled  = var.key_vault_secret_rotation_enabled
    secret_rotation_interval = "2m"
  }

  # Managed nginx. The ingress controller on the static IP is an in-cluster object applied before the first Helm
  # install (infra/devops/cluster/<env>-ingress-static-ip.yaml). default_nginx_controller decides whether AKS also
  # runs its own default controller, which takes an auto-assigned public IP: "None" = no default controller.
  web_app_routing {
    dns_zone_ids             = []
    default_nginx_controller = var.default_nginx_controller
  }

  oms_agent {
    log_analytics_workspace_id      = var.log_analytics_workspace_id
    msi_auth_for_monitoring_enabled = true
  }

  lifecycle {
    # The autoscaler changes the node count.
    ignore_changes = [default_node_pool[0].node_count]
  }

  depends_on = [azurerm_role_assignment.cluster_subnet]
}

resource "azurerm_kubernetes_cluster_node_pool" "user" {
  for_each = var.user_pools

  name                  = each.value.name
  kubernetes_cluster_id = azurerm_kubernetes_cluster.this.id
  mode                  = "User"
  vm_size               = each.value.vm_size
  vnet_subnet_id        = each.value.subnet_id
  zones                 = each.value.zones
  node_labels           = each.value.labels
  node_taints           = each.value.taints
  auto_scaling_enabled  = true
  min_count             = each.value.min_count
  max_count             = each.value.max_count
  os_disk_size_gb       = each.value.os_disk_size_gb
  max_pods              = each.value.max_pods
  tags                  = var.tags

  upgrade_settings {
    max_surge = "10%"
  }

  lifecycle {
    ignore_changes = [node_count]
  }
}

# Image pulls: the kubelet identity reads repositories. The registry uses ABAC mode, where AcrPull is not
# honoured (modules/container-registry).
resource "azurerm_role_assignment" "kubelet_registry" {
  scope                = var.container_registry_id
  role_definition_name = "Container Registry Repository Reader"
  principal_id         = azurerm_kubernetes_cluster.this.kubelet_identity[0].object_id
  principal_type       = "ServicePrincipal"
}

# Kubernetes audit log: who changed what through the API server (writes; reads are left out to keep the volume
# and cost low). The record reviewers ask for first. Container Insights below covers container logs, not this.
resource "azurerm_monitor_diagnostic_setting" "audit" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "to-log-analytics"
  target_resource_id         = azurerm_kubernetes_cluster.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category = "kube-audit-admin"
  }
}

# Container Insights through a data collection rule (managed-identity auth, ContainerLogV2).
resource "azurerm_monitor_data_collection_rule" "container_insights" {
  name                = var.data_collection_rule_name
  resource_group_name = var.resource_group_name
  location            = var.location
  kind                = "Linux"
  tags                = var.tags

  destinations {
    log_analytics {
      name                  = "workspace"
      workspace_resource_id = var.log_analytics_workspace_id
    }
  }

  data_flow {
    streams      = ["Microsoft-ContainerInsights-Group-Default"]
    destinations = ["workspace"]
  }

  data_sources {
    extension {
      name           = "ContainerInsightsExtension"
      extension_name = "ContainerInsights"
      streams        = ["Microsoft-ContainerInsights-Group-Default"]
      extension_json = jsonencode({
        dataCollectionSettings = {
          interval               = "1m"
          namespaceFilteringMode = "Off"
          enableContainerLogV2   = true
        }
      })
    }
  }
}

resource "azurerm_monitor_data_collection_rule_association" "container_insights" {
  name                    = "ContainerInsightsExtension"
  target_resource_id      = azurerm_kubernetes_cluster.this.id
  data_collection_rule_id = azurerm_monitor_data_collection_rule.container_insights.id
}
