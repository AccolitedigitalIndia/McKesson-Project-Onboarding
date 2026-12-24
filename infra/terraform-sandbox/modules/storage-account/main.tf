# A StorageV2 account with a firewall, TLS 1.2 and no anonymous blob access, plus its blob containers.
# Containers are created through the Azure control plane (storage_account_id), so the firewall never
# blocks Terraform. The account resource exposes its access keys as attributes, so assume they are in
# Terraform state even with shared keys off (README, "Rules").

resource "azurerm_storage_account" "this" {
  name                     = var.name
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = var.replication_type
  access_tier              = "Hot"
  tags                     = var.tags

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = var.shared_access_key_enabled
  public_network_access           = "Enabled"

  # Encryption at rest is always on (Microsoft-managed keys). This adds a second, independent layer
  # (infrastructure encryption). Fixed at creation: it cannot be turned on later.
  infrastructure_encryption_enabled = var.infrastructure_encryption_enabled

  blob_properties {
    versioning_enabled = var.blob_versioning_enabled

    delete_retention_policy {
      days = var.blob_soft_delete_days
    }

    container_delete_retention_policy {
      days = var.blob_soft_delete_days
    }
  }

  network_rules {
    default_action             = "Deny"
    bypass                     = var.network_bypass
    ip_rules                   = var.allowed_ip_ranges
    virtual_network_subnet_ids = var.allowed_subnet_ids
  }

  lifecycle {
    prevent_destroy = true
    # Portal-access IPs are added by hand after deployment, so a later apply must not remove them.
    ignore_changes = [network_rules[0].ip_rules]
  }
}

resource "azurerm_storage_container" "this" {
  for_each = toset(var.containers)

  name                  = each.value
  storage_account_id    = azurerm_storage_account.this.id
  container_access_type = "private"

  lifecycle {
    prevent_destroy = true
  }
}

# Retention: tier to cold, then delete. One policy per account, holding every rule.
resource "azurerm_storage_management_policy" "this" {
  count = length(var.lifecycle_rules) > 0 ? 1 : 0

  storage_account_id = azurerm_storage_account.this.id

  dynamic "rule" {
    for_each = var.lifecycle_rules
    content {
      name    = rule.value.name
      enabled = true
      filters {
        blob_types   = ["blockBlob"]
        prefix_match = [rule.value.prefix]
      }
      actions {
        base_blob {
          tier_to_cool_after_days_since_modification_greater_than    = rule.value.cold_tier == "cool" ? rule.value.cold_after_days : null
          tier_to_cold_after_days_since_modification_greater_than    = rule.value.cold_tier == "cold" ? rule.value.cold_after_days : null
          tier_to_archive_after_days_since_modification_greater_than = rule.value.cold_tier == "archive" ? rule.value.cold_after_days : null
          delete_after_days_since_modification_greater_than          = rule.value.delete_after_days > 0 ? rule.value.delete_after_days : null
        }
        # Previous versions (versioning is on by default): a delete or overwrite of the current blob, including the
        # delete above, leaves a previous version. Without this they would never be tiered or deleted, so the
        # retention would not be met. A version's age counts from when it was written.
        version {
          change_tier_to_cool_after_days_since_creation       = rule.value.cold_tier == "cool" ? rule.value.cold_after_days : null
          tier_to_cold_after_days_since_creation_greater_than = rule.value.cold_tier == "cold" ? rule.value.cold_after_days : null
          change_tier_to_archive_after_days_since_creation    = rule.value.cold_tier == "archive" ? rule.value.cold_after_days : null
          delete_after_days_since_creation                    = rule.value.delete_after_days > 0 ? rule.value.delete_after_days : null
        }
      }
    }
  }
}

# Blob read/write/delete logs. Storage logs are set on the blob service, not on the account.
resource "azurerm_monitor_diagnostic_setting" "blob" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "to-log-analytics"
  target_resource_id         = "${azurerm_storage_account.this.id}/blobServices/default"
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}
