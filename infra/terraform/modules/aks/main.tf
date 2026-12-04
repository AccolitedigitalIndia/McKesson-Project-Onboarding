# An AKS cluster in our own subnet, with its own user-assigned identity, Entra ID RBAC and workload
# identity, the Key Vault CSI driver, Web App Routing (managed nginx) and Container Insights.
# Settings match dev's current cluster where it already does them right (see envs/dev/cluster.tfvars).

resource "azurerm_user_assigned_identity" "cluster" {
  name                = var.identity_name
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

# The cluster manages load balancers and NICs in our subnet, and the ingress uses our static IP: both need
# Network Contributor, granted before the cluster exists.
resource "azurerm_role_assignment" "cluster_subnet" {
  scope                = var.subnet_id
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
  tags                = var.tags

  local_account_disabled    = true
  oidc_issuer_enabled       = true
  workload_identity_enabled = true

  automatic_upgrade_channel = var.automatic_upgrade_channel
  node_os_upgrade_channel   = var.node_os_upgrade_channel

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }

  # Node pools are declared here, not provisioned automatically (node auto-provisioning off).
  node_provisioning_profile {
    mode = "Manual"
  }

  default_node_pool {
    name                        = "system"
    vm_size                     = var.system_pool.vm_size
    vnet_subnet_id              = var.subnet_id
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

  # Managed nginx. The ingress controller is pointed at the static IP by an in-cluster object (Helm).
  web_app_routing {
    dns_zone_ids = []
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
  count = var.user_pool == null ? 0 : 1

  name                  = "user"
  kubernetes_cluster_id = azurerm_kubernetes_cluster.this.id
  mode                  = "User"
  vm_size               = var.user_pool.vm_size
  vnet_subnet_id        = var.subnet_id
  auto_scaling_enabled  = true
  min_count             = var.user_pool.min_count
  max_count             = var.user_pool.max_count
  os_disk_size_gb       = var.user_pool.os_disk_size_gb
  max_pods              = var.user_pool.max_pods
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

# Who may use the cluster: Entra groups, never named people. Each gets the listed Kubernetes RBAC role and
# the Cluster User role (needed to fetch a kubeconfig).
resource "azurerm_role_assignment" "access" {
  for_each = var.cluster_access

  scope                = azurerm_kubernetes_cluster.this.id
  role_definition_name = each.value.role
  principal_id         = each.value.principal_id
  principal_type       = "Group"
}

resource "azurerm_role_assignment" "access_cluster_user" {
  for_each = var.cluster_access

  scope                = azurerm_kubernetes_cluster.this.id
  role_definition_name = "Azure Kubernetes Service Cluster User Role"
  principal_id         = each.value.principal_id
  principal_type       = "Group"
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
