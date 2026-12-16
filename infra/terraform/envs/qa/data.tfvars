# 20-data settings for QA, built from scratch. Same size (B1ms) and version as dev.
#
# The admin password is never in a file. Before the first apply, in the same shell:
#   PowerShell: $env:TF_VAR_postgresql_administrator_password = "<password>"
#   Git Bash:   export TF_VAR_postgresql_administrator_password='<password>'
# then put it in QA's Key Vault for the apps. To change it later, set the new one the same way and raise
# administrator_password_version by one.

# On 2026-12-01 Azure refused to create B1ms in Central India, in every zone (SkuNotAvailable), although it
# listed B1ms as available. A test server in South India worked, so all of QA moved there (common.tfvars).
# zone: none, so Azure picks one.
postgresql = {
  server_version               = "18"
  sku_name                     = "B_Standard_B1ms"
  storage_mb                   = 32768
  storage_tier                 = "P4"
  auto_grow_enabled            = false
  backup_retention_days        = 7
  geo_redundant_backup_enabled = false # fixed at creation

  # Fixed at creation.
  administrator_login            = "onboard_admin"
  administrator_password_version = 1

  databases = {
    onboard = {}
  }
}

storage_archive = {
  replication_type          = "LRS"
  shared_access_key_enabled = false

  # The cluster's pods reach storage through the aks subnet's service endpoint.
  allowed_subnets = ["aks"]

  # No app in QA uses a container yet. invitation-service's Okta archive needs one
  # (OKTA_ARCHIVE_CONTAINER) when it is deployed here.
  containers = ["3-party-api-logs"] # the archive of third-party API calls (workflow-runner, ADR-0010 D8)
}

communication = {
  data_location = "India" # fixed at creation
  email_enabled = true
}
