# Offline tests: no Azure, no credentials, no state. From infra/terraform:
#   terraform -chdir=modules/conventions init
#   terraform -chdir=modules/conventions test
# CI runs them on every pull request (.github/workflows/terraform-plan.yml).

variables {
  environment = "qa"
  tags = {
    Client         = "McKesson"
    Project        = "McKesson-Provider-onboarding"
    Environment    = "QA"
    TicketID       = "000000"
    BillingType    = "Non-Billable"
    "Project cost" = "Internal/non-billable"
  }
}

run "qa_names_follow_the_rule" {
  command = plan

  assert {
    condition     = output.names.virtual_network == "vnet-mckesson-onboarding-qa"
    error_message = "VNet name: got ${output.names.virtual_network}"
  }
  assert {
    condition     = output.names.key_vault == "kv-mckesson-onb-qa"
    error_message = "Key Vault name: got ${output.names.key_vault}"
  }
  assert {
    condition     = output.names.container_registry == "acrmckessononboardingqa"
    error_message = "Registry name: got ${output.names.container_registry}"
  }
  assert {
    condition     = output.names.storage_archive == "stmckessononbqaarch"
    error_message = "Storage name: got ${output.names.storage_archive}"
  }
  assert {
    condition     = format(output.subnet_name_format, "aks") == "snet-aks-qa"
    error_message = "Subnet name: got ${format(output.subnet_name_format, "aks")}"
  }
}

run "tags_get_managedby_and_repo" {
  command = plan

  assert {
    condition     = output.tags.ManagedBy == "terraform" && output.tags.Repo == "AccolitedigitalIndia/McKesson-Project-Onboarding"
    error_message = "ManagedBy/Repo tags missing or wrong"
  }
  assert {
    condition     = output.tags.TicketID == "000000" && output.tags["Project cost"] == "Internal/non-billable"
    error_message = "The environment's own tags must pass through unchanged"
  }
}

# Dev's existing resources must get exactly their current names, or the import would try to replace them.
run "dev_names_match_the_existing_resources" {
  command = plan

  variables {
    environment = "dev"
    name_overrides = {
      key_vault          = "kv-mckesson-dev01"
      container_registry = "acrmckessononboarardingdev"
      storage_archive    = "stmckessondev01"
    }
  }

  assert {
    condition     = output.names.virtual_network == "vnet-mckesson-onboarding-dev"
    error_message = "Dev VNet name: got ${output.names.virtual_network}"
  }
  assert {
    condition     = output.names.postgresql == "psql-mckesson-onboarding-dev"
    error_message = "Dev PostgreSQL name: got ${output.names.postgresql}"
  }
  assert {
    condition     = output.names.log_analytics == "law-mckesson-onboarding-dev"
    error_message = "Dev Log Analytics name: got ${output.names.log_analytics}"
  }
  assert {
    condition     = output.names.communication_service == "acs-mckesson-onboarding-dev"
    error_message = "Dev ACS name: got ${output.names.communication_service}"
  }
  assert {
    condition     = format(output.subnet_name_format, "db") == "snet-db-dev"
    error_message = "Dev DB subnet name: got ${format(output.subnet_name_format, "db")}"
  }
  assert {
    condition     = output.names.key_vault == "kv-mckesson-dev01" && output.names.container_registry == "acrmckessononboarardingdev" && output.names.storage_archive == "stmckessondev01"
    error_message = "Overrides must win over the computed names"
  }
}

run "empty_ticket_is_refused" {
  command = plan

  variables {
    tags = {
      Client      = "McKesson"
      Project     = "McKesson-Provider-onboarding"
      Environment = "QA"
      TicketID    = ""
      BillingType = "Non-Billable"
    }
  }

  expect_failures = [var.tags]
}

run "unknown_override_key_is_refused" {
  command = plan

  variables {
    name_overrides = { keyvault = "kv-typo" }
  }

  expect_failures = [output.names]
}

run "too_long_key_vault_name_is_refused" {
  command = plan

  variables {
    workload_short = "mckesson-onboarding-x" # kv-mckesson-onboarding-x-qa = 27 characters, limit 24
  }

  expect_failures = [output.names]
}

run "bad_environment_name_is_refused" {
  command = plan

  variables {
    environment = "Dev-1"
  }

  expect_failures = [var.environment]
}
