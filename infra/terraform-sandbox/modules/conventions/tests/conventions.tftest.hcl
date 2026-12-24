# Offline tests: no Azure, no credentials, no state. From infra/terraform-sandbox:
#   terraform -chdir=modules/conventions init
#   terraform -chdir=modules/conventions test

variables {
  environment = "sandbox"
  tags = {
    Client         = "McKesson"
    Project        = "McKesson-Onboarding"
    Environment    = "sandbox"
    TicketID       = "157338"
    BillingType    = "Non-Billable"
    "Project cost" = "Internal/non-billable"
  }
}

run "sandbox_names_follow_the_rule" {
  command = plan

  assert {
    condition     = output.names.virtual_network == "vnet-mckesson-onboarding-sandbox"
    error_message = "VNet name: got ${output.names.virtual_network}"
  }
  assert {
    condition     = output.names.key_vault == "kv-mckesson-onb-sandbox"
    error_message = "Key Vault name: got ${output.names.key_vault}"
  }
  assert {
    condition     = output.names.container_registry == "acrmckessononboardingsandbox"
    error_message = "Registry name: got ${output.names.container_registry}"
  }
  assert {
    # 24 characters: exactly Azure's limit. A longer environment name fails the plan (outputs.tf preconditions).
    condition     = output.names.storage_archive == "stmckessononbsandboxarch"
    error_message = "Storage name: got ${output.names.storage_archive}"
  }
  assert {
    condition     = format(output.subnet_name_format, "aks-frontend") == "snet-aks-frontend-sandbox"
    error_message = "Subnet name: got ${format(output.subnet_name_format, "aks-frontend")}"
  }
  assert {
    condition     = format(output.private_endpoint_name_format, "kv") == "pep-kv-mckesson-onboarding-sandbox"
    error_message = "Private endpoint name: got ${format(output.private_endpoint_name_format, "kv")}"
  }
}

run "nonprod_scope_names_the_shared_resources" {
  command = plan

  variables {
    environment = "nonprod"
  }

  assert {
    condition     = output.names.postgresql == "psql-mckesson-onboarding-nonprod"
    error_message = "Shared PostgreSQL name: got ${output.names.postgresql}"
  }
  assert {
    condition     = output.names.front_door_profile == "afd-mckesson-onboarding-nonprod"
    error_message = "Front Door name: got ${output.names.front_door_profile}"
  }
  assert {
    condition     = output.names.waf_policy == "wafmckessononboardingnonprod"
    error_message = "WAF policy name must be letters and digits only: got ${output.names.waf_policy}"
  }
}

run "tags_get_managedby_and_repo" {
  command = plan

  assert {
    condition     = output.tags.ManagedBy == "terraform" && output.tags.Repo == "AccolitedigitalIndia/McKesson-Project-Onboarding"
    error_message = "ManagedBy/Repo tags missing or wrong"
  }
  assert {
    condition     = output.tags.TicketID == "157338" && output.tags["Project cost"] == "Internal/non-billable"
    error_message = "The environment's own tags must pass through unchanged"
  }
}

run "unknown_override_key_is_rejected" {
  command = plan

  variables {
    name_overrides = { not_a_real_key = "x" }
  }

  expect_failures = [output.names]
}

run "too_long_environment_is_rejected" {
  command = plan

  variables {
    environment = "sandboxxxxx"
  }

  expect_failures = [var.environment]
}

run "missing_required_tag_is_rejected" {
  command = plan

  variables {
    tags = {
      Client  = "McKesson"
      Project = "McKesson-Onboarding"
    }
  }

  expect_failures = [var.tags]
}
