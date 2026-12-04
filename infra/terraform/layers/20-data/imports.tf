# Adopts dev's existing data resources into state instead of creating them. Only when
# import_existing = true (envs/dev/common.tfvars); in QA every block below has nothing to import.
# Read layers/10-foundation/imports.tf for what the first plan should show.
#
# Settings that are fixed at creation (PostgreSQL subnet, database collation, ACS data location, ...) show
# as "must be replaced" if the code differs from Azure. prevent_destroy then stops the plan with an error:
# nothing is deleted, but the setting in envs/dev/data.tfvars must be corrected.

locals {
  import_once = var.import_existing ? toset(["existing"]) : toset([])
  rg_id       = data.azurerm_resource_group.this.id
}

import {
  for_each = local.import_once
  to       = module.postgresql.azurerm_postgresql_flexible_server.this
  id       = "${local.rg_id}/providers/Microsoft.DBforPostgreSQL/flexibleServers/${local.names.postgresql}"
}

import {
  for_each = var.import_existing ? var.postgresql.databases : {}
  to       = module.postgresql.azurerm_postgresql_flexible_server_database.this[each.key]
  id       = "${local.rg_id}/providers/Microsoft.DBforPostgreSQL/flexibleServers/${local.names.postgresql}/databases/${each.key}"
}

import {
  for_each = local.import_once
  to       = module.storage_archive.azurerm_storage_account.this
  id       = "${local.rg_id}/providers/Microsoft.Storage/storageAccounts/${local.names.storage_archive}"
}

import {
  for_each = var.import_existing ? toset(var.storage_archive.containers) : toset([])
  to       = module.storage_archive.azurerm_storage_container.this[each.value]
  id       = "${local.rg_id}/providers/Microsoft.Storage/storageAccounts/${local.names.storage_archive}/blobServices/default/containers/${each.value}"
}

import {
  for_each = local.import_once
  to       = module.communication.azurerm_communication_service.this
  id       = "${local.rg_id}/providers/Microsoft.Communication/communicationServices/${local.names.communication_service}"
}
