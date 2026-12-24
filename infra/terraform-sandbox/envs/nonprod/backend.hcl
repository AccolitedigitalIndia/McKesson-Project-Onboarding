# State of the resources shared by every non-prod environment (the shared PostgreSQL server, Front Door).
# Its own container, so who can read it is decided separately from sandbox's.
resource_group_name  = "rg-mckesson-onboarding-tfstate"
storage_account_name = "stmckonboardtfstate"
container_name       = "tfstate-nonprod"
use_azuread_auth     = true
