# The subscription and the sign-in are never in code:
#   laptop: az login + ARM_SUBSCRIPTION_ID
#   CI:     ARM_USE_OIDC, ARM_CLIENT_ID, ARM_TENANT_ID, ARM_SUBSCRIPTION_ID (GitHub OIDC, no secret)
provider "azurerm" {
  features {}

  # Registering resource providers needs subscription-level rights, which the Terraform identities
  # do not have. Providers this code needs must already be registered on the subscription.
  resource_provider_registrations = "none"

  # Use Entra ID, not storage account keys, for any storage data-plane call.
  storage_use_azuread = true
}
