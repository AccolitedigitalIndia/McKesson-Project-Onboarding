# Where sandbox's Terraform state lives: the shared state account in its own resource group, one container per
# environment (or scope), one file per layer. The file name is passed at init with -backend-config="key=<layer>.tfstate"
# (scripts/run-layer.sh does this). Entra ID sign-in only: the account has shared keys off.
resource_group_name  = "rg-mckesson-onboarding-tfstate"
storage_account_name = "stmckonboardtfstate"
container_name       = "tfstate-sandbox"
use_azuread_auth     = true
