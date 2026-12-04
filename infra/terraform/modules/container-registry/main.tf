# A container registry with the admin user and anonymous pull off. Repository permissions use ABAC mode,
# like dev's registry: pull access is the "Container Registry Repository Reader" role (granted to the
# cluster in layers/30-cluster). In this mode the classic AcrPull role is not honoured.

resource "azurerm_container_registry" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = var.sku
  tags                = var.tags

  admin_enabled                 = false
  anonymous_pull_enabled        = false
  public_network_access_enabled = true
  role_assignment_mode          = "AbacRepositoryPermissions"

  # Images are rebuilt by CI, but deleting the registry breaks every running cluster that pulls from it.
  lifecycle {
    prevent_destroy = true
  }
}

# Who may push images (and read them): Entra groups, never named people. ABAC mode needs the repository
# roles; AcrPush is not honoured.
resource "azurerm_role_assignment" "repository_writers" {
  for_each = var.repository_writer_group_ids

  scope                = azurerm_container_registry.this.id
  role_definition_name = "Container Registry Repository Writer"
  principal_id         = each.value
  principal_type       = "Group"
}

resource "azurerm_monitor_diagnostic_setting" "this" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "to-log-analytics"
  target_resource_id         = azurerm_container_registry.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}
