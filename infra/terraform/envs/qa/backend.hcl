# Where QA's state lives. Same storage account as dev, separate container. One file per layer: the
# file name is passed at init with -backend-config="key=<layer>.tfstate" (scripts/run-layer.sh does this).
# Keep storage_account_name in step with envs/dev/backend.hcl.
# For now the state account sits in QA's resource group; it moves to rg-mckesson-onboarding-tfstate later
# (layers/00-bootstrap/README.md, "Moving the state account").
resource_group_name  = "rg-mckesson-onboarding-account-qa"
storage_account_name = "stmckonboardtfstate"
container_name       = "tfstate-qa"
use_azuread_auth     = true
