# The apps that run in sandbox: one entry each, same as QA (envs/qa/workloads.tfvars in infra/terraform). Each gets a
# managed identity id-<app>-sandbox that its Kubernetes service account may act as, and may read the Key Vault's
# secrets. The namespace is the one sandbox's Helm release goes into.
#
# Sandbox matches dev: it includes workflow-worker, which QA does not have.

workloads = {
  bff-customer = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "bff-customer"
    key_vault       = "secrets_user"
  }

  user-service = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "user-service"
    key_vault       = "secrets_user"
  }

  invitation-service = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "invitation-service"
    key_vault       = "secrets_user"
  }

  bff-internal = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "bff-internal"
    key_vault       = "secrets_user"
  }

  workflow-runner = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "workflow-runner"
    key_vault       = "secrets_user"

    # Writes the archive of third-party API calls (INTEGRATION_AUDIT_*, ADR-0011 D8), as in dev. The container is
    # created in platform.tfvars (storage_archive.containers).
    storage_containers = {
      "3-party-api-logs" = "blob_contributor"
    }
  }

  # The case service: internal-only, called by the workflow runner. Part of the customer release (onboarding). As in dev.
  case-service = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "case-service"
    key_vault       = "secrets_user"
  }

  # The configurator-service: owns the `config` schema; its own Helm release (onboarding-configurator). As in dev.
  configurator-service = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "configurator-service"
    key_vault       = "secrets_user"
  }

  # The Job that writes the case-service keys into the vault from inside the cluster
  # (infra/devops/jobs/case-service-secrets.yaml, run by the deploy workflow). The only workload that may WRITE
  # secrets: "Key Vault Secrets Officer" on this vault. As in dev.
  secrets-writer = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "secrets-writer"
    key_vault       = "secrets_officer"
  }

  onboard-rules = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "onboard-rules"
    key_vault       = "secrets_user"
  }

  onboard-mcp = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "onboard-mcp"
    key_vault       = "secrets_user"
  }

  # Dev has this one (id-workflow-worker-dev); QA does not. Same shape as dev's.
  workflow-worker = {
    namespace       = "bounteous-mack-onboard-sandbox"
    service_account = "workflow-worker"
    key_vault       = "secrets_user"
  }
}
