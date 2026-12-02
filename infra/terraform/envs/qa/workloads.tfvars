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
}
