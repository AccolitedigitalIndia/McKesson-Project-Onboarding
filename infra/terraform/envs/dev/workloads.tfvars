# The apps that run in dev's cluster: one entry each. For each entry, 30-cluster creates a managed identity
# (id-<app>-dev), a federated credential that lets the app's Kubernetes service account act as that
# identity, and only the permissions listed. The identity's client ID (output workload_identity_client_ids)
# goes into the Helm values (keyVault.workloadIdentityClientId).
#
# The Helm charts deploy bff-customer (service account bff-customer, also used by the migration job) and, in their own
# releases, the staff app, the worker, the rule service and the MCP server, all into
# bounteous-mack-onboard-dev (values-customer-okta-dev.yaml).

workloads = {
  bff-customer = {
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "bff-customer"
    key_vault       = "secrets_user"
  }

  # The staff API. Reads its secrets from the vault (database, Okta, session keys, its key at the worker).
  bff-internal = {
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "bff-internal"
    key_vault       = "secrets_user"
  }

  # The workflow runner: its own Helm release (onboarding-workflow). Reads the database URL, its token map and its keys at the user-service and the configurator-service (secret values are set by hand).
  workflow-runner = {
    namespace       = "bounteous-mack-onboard-dev"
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
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "secrets-writer"
    key_vault       = "secrets_officer"
  }

  # The case service: internal-only, called by the workflow runner. Part of the customer release (onboarding).
  case-service = {
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "case-service"
    key_vault       = "secrets_user"
  }

  # The configurator-service: owns the `config` schema; its own Helm release (onboarding-configurator). Reads the database URL, its
  # token map and its key at the user-service (secret values are set by hand).
  # WARNING (dev): the identity id-configurator-service-dev, its federated credential AND its "Key Vault Secrets User" role
  # assignment on kv-mckesson-dev01 (key_vault = "secrets_user" below) were created BY HAND (2026-12-20).
  # Dev has no Terraform state yet (README: "Dev import, then dev cluster rebuild", not run yet), so there is nothing to import today.
  # Include all three in that dev import, or the first apply tries to create them and fails/duplicates.
  # Note: the hand-made federated credential is named `aks-dev`; the module names it `<namespace>-<service_account>`, so expect a replace in the plan.
  configurator-service = {
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "configurator-service"
    key_vault       = "secrets_user"
  }

  # The rule service and the MCP server: one Helm release (onboarding-rules), a service account each.
  onboard-rules = {
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "onboard-rules"
    key_vault       = "secrets_user"
  }

  onboard-mcp = {
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "onboard-mcp"
    key_vault       = "secrets_user"
  }
}
