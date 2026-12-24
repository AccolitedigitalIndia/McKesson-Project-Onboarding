terraform {
  required_version = "~> 1.17"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.15"
    }
  }

  # Partial configuration: the values come from envs/<env>/backend.hcl, and the state file name
  # (key = "<layer>.tfstate") is passed at init. See ../../README.md.
  backend "azurerm" {}
}
