# The subscription and the sign-in are never in code:
#   laptop: az login + ARM_SUBSCRIPTION_ID
#   CI:     ARM_USE_OIDC, ARM_CLIENT_ID, ARM_TENANT_ID, ARM_SUBSCRIPTION_ID (GitHub OIDC, no secret)
provider "azurerm" {
  features {
    # A deleted vault stays recoverable (and QA's purge protection forbids purging anyway).
    key_vault {
      purge_soft_delete_on_destroy = false
    }
    # A deleted workspace is removed for good, so one of the same name can be created again (in any region).
    log_analytics_workspace {
      permanently_delete_on_destroy = true
    }
  }

  # Registering resource providers needs subscription-level rights, which the Terraform identities
  # do not have. Providers this code needs must already be registered on the subscription.
  resource_provider_registrations = "none"

  # Use Entra ID, not storage account keys, for any storage data-plane call.
  storage_use_azuread = true
}
