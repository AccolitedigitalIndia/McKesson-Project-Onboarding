# 20-data settings for dev. Every value matches what is in Azure today (read 2026-11-30), so the import
# changes nothing but tags. Settings marked "fixed at creation" would replace the resource if changed:
# prevent_destroy stops such a plan with an error.

postgresql = {
  server_version               = "18"
  sku_name                     = "B_Standard_B1ms"
  storage_mb                   = 32768
  storage_tier                 = "P4"
  zone                         = "3"
  auto_grow_enabled            = false
  backup_retention_days        = 7
  geo_redundant_backup_enabled = false # fixed at creation

  # Not set on purpose: no high availability, the system-managed maintenance window, and the existing admin
  # login and password (Terraform never touches them on this server).

  # Entra sign-in, next to the admin password (which stays on). Needed so the deploy identity can be the server's
  # Entra administrator (30-cluster, github_deploy.postgresql_admin) and create Temporal's role and databases from the
  # pipeline. Apply 20-data before 30-cluster. If it was switched on by hand, this keeps it on.
  active_directory_auth_enabled = true

  # azure.extensions on the server. BTREE_GIST was already set; BTREE_GIN is for Temporal's visibility schema
  # (set by hand on 2026-12-17, so the first plan after this change imports the parameter, or shows no change).
  allowed_extensions = ["BTREE_GIST", "BTREE_GIN"]

  # Charset and collation are fixed at creation. These are Azure's defaults; if the plan says the database
  # must be replaced, set them to the database's real values.
  databases = {
    onboard = {}

    # Temporal (self-hosted, ADR-0010): its own databases, never the onboarding one. The role `temporal`, its
    # password and the grants are made from inside the cluster (infra/devops/jobs/temporal-db-setup.yaml): the
    # server is private, so Terraform cannot reach it. Created by hand on 2026-12-17; the first plan after this
    # change needs `import_existing` (or an import block) for these two, like the onboard database.
    temporal            = {}
    temporal_visibility = {}
  }
}

storage_archive = {
  replication_type = "LRS"

  # On today. Switch off once nothing uses account keys or SAS tokens.
  shared_access_key_enabled = true

  # Not read on 2026-11-30 (the firewall blocked the listing). Fill in from:
  #   az storage account show -g rg-mckesson-onboarding-account-dev -n stmckessondev01 --query networkRuleSet
  #   az storage container list --account-name stmckessondev01 --auth-mode login --query "[].name"
  # until the plan shows no change to network_rules and no container to create.
  network_bypass    = ["AzureServices"]
  allowed_ip_ranges = []
  allowed_subnets   = []
  # 3-party-api-logs: the archive of third-party API calls (workflow-runner, ADR-0010 D8). Review the plan first:
  # the list above was not read, so confirm it only creates this container.
  containers = ["3-party-api-logs"]

  # Retention of the archive (ADR-0010 D8): hot 30 days, then cold, deleted after 7 years. Keep these numbers equal to
  # INTEGRATION_AUDIT_HOT_DAYS / _DELETE_AFTER_DAYS in the workflow-runner values; the app only writes, this carries it out.
  # This creates the account's management policy: the plan must show no existing policy being replaced.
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

communication = {
  data_location = "Asia Pacific" # fixed at creation

  # Dev's ACS has no email service or domain today, so it cannot send. Off for the import; switching it on
  # creates the email service and an Azure-managed domain and links them.
  email_enabled = false
}
