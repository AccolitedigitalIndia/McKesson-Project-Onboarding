# tflint settings for every module and layer. CI runs, from this folder (.github/workflows/terraform-plan.yml):
#   tflint --init
#   tflint --recursive --config "$PWD/.tflint.hcl"

config {
  # Also inspect the local modules a layer calls.
  call_module_type = "local"
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

plugin "azurerm" {
  enabled = true
  # Check for a newer release when you first run it:
  # https://github.com/terraform-linters/tflint-ruleset-azurerm/releases
  version = "0.27.0"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}
