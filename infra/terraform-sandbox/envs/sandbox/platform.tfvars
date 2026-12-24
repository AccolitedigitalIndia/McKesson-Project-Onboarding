# 40-platform settings for sandbox: monitoring, Key Vault, container registry, ingress IP, storage, ACS email,
# the private endpoints (Key Vault, storage, the shared PostgreSQL server) and the optional jump host.
# The shared PostgreSQL server comes from 10-shared-data (scope nonprod): apply that first.

# An Azure name for the ingress IP (mck-onboarding-sandbox.centralindia.cloudapp.azure.com), so that the ingress can
# get a valid certificate for it without the IT team. Front Door uses it as the origin host header until the
# custom host names exist. Remove it if it is not wanted; the name is unique per region.
ingress_dns_label = "mck-onboarding-sandbox"

log_analytics_retention_in_days = 30
log_analytics_daily_quota_gb    = -1

# Who is e-mailed when an alert fires, label => address. Empty creates no action group and no alerts.
# Add the team's distribution list once there is one.
alert_emails = {}

# OFF for sandbox only: the environment is disposable, and purge protection (which cannot be undone) would keep a
# deleted vault's name taken for 90 days, blocking a rebuild. Dev, QA and prod: on.
key_vault_purge_protection_enabled   = false
key_vault_soft_delete_retention_days = 90

# Public IPs allowed through the Key Vault firewall, so the portal works. Empty for now: with an empty list the
# vault is reachable only through its private endpoint. The apps use the private endpoint and need no entry here.
# Portal-access IPs are added by hand after deployment (Networking tab) and are not tracked here: the modules ignore
# changes to the IP list, so an apply does not remove them. Leave this empty.
key_vault_allowed_ip_ranges = []

# Standard keeps ACR public with Entra sign-in. Private endpoints need Premium: decide after the JFrog decision.
container_registry_sku = "Standard"

# The cloud team's way in. Generate a key, keep the private half, paste the public half:
#   ssh-keygen -t ed25519 -f ~/.ssh/jump_sandbox -C "jump-sandbox"
# Bastion "Developer" is free and needs no subnet. If Azure does not offer it in this region, use "Basic" and add an
# AzureBastionSubnet (/26) to the subnets above.
# Left as null so that nothing is created until the key is set. Set to an object to switch the jump host on:
#   jump_host = { admin_public_key = "ssh-ed25519 AAAA... jump-sandbox" }
jump_host = null

# --- Data resources (storage, ACS, shared PostgreSQL endpoint) ---

shared_postgresql = {
  server_name         = "psql-mckesson-onboarding-nonprod"
  resource_group_name = "rg-mckesson-onboarding-data-nonprod"
}

storage_archive = {
  replication_type          = "LRS"
  shared_access_key_enabled = false # apps and people sign in with Entra ID; no account keys or SAS

  # Second layer of encryption at rest (on top of Microsoft-managed keys). Fixed at creation.
  infrastructure_encryption_enabled = true
  blob_soft_delete_days             = 14

  # Public IPs allowed through the storage firewall, so the portal works. Empty for now (private endpoint only).
  # Portal-access IPs are added by hand after deployment, as for Key Vault. Leave this empty.
  allowed_ip_ranges = []

  # 3-party-api-logs: the archive of third-party API calls (workflow-runner, ADR-0011 D8), as in dev.
  # invitation-service's Okta archive needs a container (OKTA_ARCHIVE_CONTAINER) when it is deployed here.
  containers = ["3-party-api-logs"]

  # Retention of the archive (ADR-0011 D8), same as dev: hot 30 days, then cold, deleted after 7 years. This is the only
  # place the numbers are set: the app writes to the hot tier.
  lifecycle_rules = [
    {
      name              = "integration-audit-retention"
      prefix            = "3-party-api-logs/exchanges/"
      cold_after_days   = 30
      cold_tier         = "cold"
      delete_after_days = 2555
    }
  ]
}

# data_location is FIXED AT CREATION and decides where ACS stores its data. QA uses "India"; the client is North
# American, so confirm with McKesson before the first apply whether "United States" is required.
communication = {
  data_location = "India"
  email_enabled = true
}
