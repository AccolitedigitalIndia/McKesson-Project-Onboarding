# The apps that run in dev's cluster: one entry each. For each entry, 30-cluster creates a managed identity
# (id-<app>-dev), a federated credential that lets the app's Kubernetes service account act as that
# identity, and only the permissions listed. The identity's client ID (output workload_identity_client_ids)
# goes into the Helm values (keyVault.workloadIdentityClientId).
#
# The Helm chart deploys bff-customer (service account bff-customer, also used by the migration job) into
# bounteous-mack-onboard-dev (values-customer-okta-dev.yaml).

workloads = {
  bff-customer = {
    namespace       = "bounteous-mack-onboard-dev"
    service_account = "bff-customer"
    key_vault       = "secrets_user"
  }
}
