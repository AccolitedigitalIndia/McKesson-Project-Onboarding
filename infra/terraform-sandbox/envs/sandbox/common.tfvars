# Settings every sandbox layer reads. Layer-specific settings are in the other files in this folder.

environment         = "sandbox"
location            = "centralindia"
resource_group_name = "rg-mckesson-onboarding-account-sandbox"

# TicketID is the request for the sandbox resource groups (the same on all four).
tags = {
  Client         = "McKesson"
  Project        = "McKesson-Onboarding"
  Environment    = "sandbox"
  TicketID       = "157338"
  BillingType    = "Non-Billable"
  "Project cost" = "Internal/non-billable"
}

diagnostics_enabled       = true
ingress_public_ip_enabled = true
