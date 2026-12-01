# Where dev's state lives. One container per environment, one file per layer: the file name is
# passed at init with -backend-config="key=<layer>.tfstate" (scripts/run-layer.sh does this).
# 00-bootstrap creates this storage account. Storage names are globally unique, so confirm the name
# is free when the bootstrap runs and change it here (and in envs/qa) if not.
resource_group_name  = "rg-mckesson-onboarding-tfstate"
storage_account_name = "stmckonboardtfstate"
container_name       = "tfstate-dev"
use_azuread_auth     = true
