# Settings every shared non-prod layer reads. "nonprod" is a scope, not an environment: it holds what sandbox,
# dev, qa and stage share. Layer-specific settings are in the other files in this folder.

environment = "nonprod"

# Must equal the environments' region: a private endpoint has to be in its VNet's region, and a server in another
# region would add latency and cross-region traffic to every query.
location = "centralindia"

tags = {
  # "Mckesson " (lower-case k, trailing space) is what Azure Policy copies from the resource group tag onto every
  # resource in the nonprod groups; any other value is rewritten and shows up as drift on each plan. If the admin team
  # corrects the resource group tag to "McKesson", change this back to match.
  Client         = "Mckesson "
  Project        = "McKesson-Onboarding"
  Environment    = "nonprod"
  TicketID       = "157338"
  BillingType    = "Non-Billable"
  "Project cost" = "Internal/non-billable"
}

diagnostics_enabled       = true
ingress_public_ip_enabled = true # unused by the shared layers; every layer declares it

# Each layer looks up its own resource group. The data layer's is set in shared-data.tfvars, the edge layer's in
# edge.tfvars (the groups differ per layer).
resource_group_name = "rg-mckesson-onboarding-data-nonprod"
