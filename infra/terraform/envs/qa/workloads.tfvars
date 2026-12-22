# The apps that run in QA's cluster: one entry each. Same shape as envs/dev/workloads.tfvars.
# An app can be switched on in dev before it is added here. The difference between the two files
# shows what differs between the environments.
#
# The namespace is the one QA's Helm release goes into (there is no QA values file in infra/devops yet).

workloads = {
  bff-customer = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "bff-customer"
    key_vault       = "secrets_user"
  }

  user-service = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "user-service"
    key_vault       = "secrets_user"
  }

  # Reads its Okta Management API credentials from the vault itself, as well as its synced secrets.
  invitation-service = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "invitation-service"
    key_vault       = "secrets_user"
  }

  # The staff API. Reads its secrets from the vault (database, Okta, session keys, its key at the worker).
  bff-internal = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "bff-internal"
    key_vault       = "secrets_user"
  }

  # The workflow runner: its own Helm release (onboarding-workflow). Reads the database URL, its token map and its keys at the user-service and the configurator-service (secret values are set by hand).
  workflow-runner = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "workflow-runner"
    key_vault       = "secrets_user"

    # Writes the archive of third-party API calls (INTEGRATION_AUDIT_*, ADR-0011 D8). The container is created
    # in data.tfvars (storage_archive.containers).
    storage_containers = {
      "3-party-api-logs" = "blob_contributor"
    }
  }

  # The Job that writes the case-service keys into the vault from inside the cluster (infra/devops/jobs/case-service-secrets.yaml,
  # run by the deploy workflow). The only workload that may WRITE secrets: "Key Vault Secrets Officer" on this vault.
  secrets-writer = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "secrets-writer"
    key_vault       = "secrets_officer"
  }

  # The case service: internal-only, called by the workflow runner. Part of the customer release (onboarding).
  case-service = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "case-service"
    key_vault       = "secrets_user"
  }

  # The configurator-service: owns the `config` schema; its own Helm release (onboarding-configurator). Reads the database URL, its
  # token map and its key at the user-service (secret values are set by hand).
  # Expected: the QA identity does not exist yet; it is created by the next apply of 30-cluster (nothing to import).
  configurator-service = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "configurator-service"
    key_vault       = "secrets_user"
  }

  # The rule service and the MCP server: one Helm release (onboarding-rules), a service account each.
  onboard-rules = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "onboard-rules"
    key_vault       = "secrets_user"
  }

  onboard-mcp = {
    namespace       = "bounteous-mack-onboard-qa"
    service_account = "onboard-mcp"
    key_vault       = "secrets_user"
  }
}
