# Settings every QA layer reads. Layer-specific settings are in the other files in this folder.

# Region South India: on 2026-12-01 Azure would not create a B1ms PostgreSQL server in Central India
# (SkuNotAvailable). Dev stays in Central India.
environment         = "qa"
location            = "southindia"
resource_group_name = "rg-mckesson-onboarding-account-qa"

# Same values as dev except Environment and TicketID. TicketID is the request for QA's resource group.
tags = {
  Client         = "McKesson"
  Project        = "McKesson-Provider-onboarding"
  Environment    = "QA"
  TicketID       = "155857"
  BillingType    = "Non-Billable"
  "Project cost" = "Internal/non-billable"
}

# The first QA vault (kv-mckesson-onb-qa, Central India) was deleted for the move to South India. Purge
# protection keeps a deleted vault's name taken until 2027-03-01, so QA's vault has a new name.
name_overrides = {
  key_vault = "kv-mckesson-onboard-qa"
}

# QA is built from scratch: nothing to import.
import_existing           = false
diagnostics_enabled       = true
ingress_public_ip_enabled = true
