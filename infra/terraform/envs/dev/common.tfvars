# Settings every dev layer reads. Layer-specific settings are in the other files in this folder.

environment         = "dev"
location            = "centralindia"
resource_group_name = "rg-mckesson-onboarding-account-dev"

# Based on the tags already on the dev resources (their Project tag says "...-Phase2"; this drops the
# phase). ManagedBy and Repo are added by modules/conventions. The resource group is not managed by
# Terraform and keeps its own tags. TicketID is the request that created dev's resource group.
tags = {
  Client         = "McKesson"
  Project        = "McKesson-Provider-onboarding"
  Environment    = "Development"
  TicketID       = "149516"
  BillingType    = "Non-Billable"
  "Project cost" = "Internal/non-billable"
}

# Dev resources that already exist under names that do not follow the naming rule. They are imported
# under these exact names, because renaming them would recreate them.
name_overrides = {
  key_vault          = "kv-mckesson-dev01"
  container_registry = "acrmckessononboarardingdev"
  storage_archive    = "stmckessondev01"
  # The rebuilt dev cluster sits next to the current aks-mckesson-onboarding-dev, so it needs its own name.
  kubernetes_cluster = "aks-mckesson-onboarding-dev-01"
}

# Dev's resources already exist: adopt them (imports.tf in 10-foundation and 20-data) instead of creating
# them. Harmless to leave on after the import.
import_existing = true

# Off for the import, so its plan only adopts what exists. Turn on in a later pull request (adds a diagnostic
# setting per resource; dev has none today).
diagnostics_enabled = false

# Off until the dev cluster rebuild: dev's ingress today uses an AKS-managed IP (4.187.181.218) of the
# current cluster. The rebuilt cluster gets a static IP, which changes the nip.io host names and the
# Okta redirect URLs built on them.
ingress_public_ip_enabled = false
