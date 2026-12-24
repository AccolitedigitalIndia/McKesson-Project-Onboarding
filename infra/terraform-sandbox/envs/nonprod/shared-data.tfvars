# 10-shared-data settings: ONE PostgreSQL flexible server for every non-prod environment, one database each.
#
# The admin password is never in a file. Before the first apply, in the same shell:
#   PowerShell: $env:TF_VAR_postgresql_administrator_password = "<password>"
#   Git Bash:   export TF_VAR_postgresql_administrator_password='<password>'
# then put it in the Key Vault of each environment that needs it. To change it later, set the new one the same way
# and raise administrator_password_version by one.

resource_group_name = "rg-mckesson-onboarding-data-nonprod"

log_analytics_retention_in_days = 30
log_analytics_daily_quota_gb    = -1
alert_emails                    = {} # add the team's address to switch on the CPU, storage and CPU-credit alerts

# Same size, version and storage as dev and QA (read from Azure 2026-12-16: B1ms, 32 GB, PostgreSQL 18).
#
# REGION: this subscription cannot create a PostgreSQL flexible server in Central India. B1ms was refused on
# 2026-12-01 and again on 2026-12-16, and so was B2s ("SkuNotAvailable"), although Azure lists both as available. QA's
# server was built in South India for that reason. So the SERVER is in South India while the rest of non-prod stays
# in Central India: each environment reaches it through a private endpoint in its own VNet, which does not have to be
# in the server's region. South India has no availability zones (zone stays null). The Log Analytics workspace stays
# in Central India; diagnostics may cross regions.
#
# B1ms is enough for one environment. When dev, QA and stage join the server, size it up (online, with a short
# restart) and watch the cpu_credits_remaining metric.
postgresql = {
  location       = "southindia"
  server_version = "18"
  sku_name       = "B_Standard_B1ms"
  storage_mb     = 32768
  storage_tier   = "P4"
  zone           = null # let Azure choose; a fixed zone is the usual cause of SkuNotAvailable
  # On: a full disk makes the server read-only. Storage only grows, never shrinks. When Azure has grown it, raise
  # storage_mb and storage_tier above to the new values, or the next plan tries to shrink it and is refused.
  auto_grow_enabled            = true
  backup_retention_days        = 7
  geo_redundant_backup_enabled = false # fixed at creation

  # Fixed at creation.
  administrator_login            = "onboard_admin"
  administrator_password_version = 1

  # Both sign-in methods on. Turn password_auth_enabled off once Entra sign-in is set up.
  # No Entra administrator yet (no group exists). When one does, add:
  #   entra_administrator = { object_id = "<group object ID>", name = "<group name>" }
  password_auth_enabled         = true
  active_directory_auth_enabled = true

  # One database per environment. Add one here when dev, qa or stage joins.
  databases = {
    onboard_sandbox = {}

    # Temporal (self-hosted, ADR-0010): its own databases, never the onboarding one. Suffixed with the environment
    # because the server is shared (dev uses plain temporal / temporal_visibility on its own server). The role
    # (e.g. temporal_sandbox), its password and the grants are made once by hand from inside the cluster: the server
    # is private and no deploy identity is a server administrator. infra/devops/jobs/temporal-db-setup.yaml and the
    # sandbox Temporal Helm values must use these names (not yet done: sandbox deployment files).
    temporal_sandbox            = {}
    temporal_visibility_sandbox = {}
  }

  # Changing shared_preload_libraries restarts the server (about a minute; every database on it is offline).
  server_parameters = {
    # Extensions the app may create. The migrations need BTREE_GIST (WFE_0001); BTREE_GIN matches dev. PGAUDIT lets
    # a migration run CREATE EXTENSION pgaudit, which adds the object names to DDL audit lines.
    "azure.extensions" = "BTREE_GIST,BTREE_GIN,PGAUDIT"

    # Audit log (HIPAA audit controls): pg_cron and pg_stat_statements are Azure's defaults, kept; pgaudit added.
    # ddl = schema changes, role = users, grants and passwords. Data reads and writes are not logged (volume);
    # add "write" for an environment that holds real data. The lines go to Log Analytics with the server's logs.
    "shared_preload_libraries" = "pg_cron,pg_stat_statements,pgaudit"
    "pgaudit.log"              = "ddl,role"
  }
}
