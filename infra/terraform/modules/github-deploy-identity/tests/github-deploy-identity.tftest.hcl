# Offline tests (mock provider, no Azure): what the identity trusts and where its roles apply.
# CI runs them on every pull request (.github/workflows/terraform-plan.yml).

mock_provider "azurerm" {}

variables {
  name                  = "id-github-deploy-qa"
  resource_group_name   = "rg-mckesson-onboarding-account-qa"
  location              = "southindia"
  tags                  = {}
  repository            = "AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083"
  refs                  = ["refs/heads/dev"]
  container_registry_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.ContainerRegistry/registries/acrmckessononboardingqa"
  cluster_id            = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/aks-mckesson-onboarding-qa"
  namespace             = "bounteous-mack-onboard-qa"
}

run "trusts_only_the_listed_ref" {
  command = plan

  assert {
    condition     = length(azurerm_federated_identity_credential.this) == 1
    error_message = "Expected one federated credential per ref."
  }
  assert {
    condition     = azurerm_federated_identity_credential.this["refs/heads/dev"].subject == "repo:AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083:ref:refs/heads/dev"
    error_message = "The subject must be GitHub's immutable format for a branch: repo:<owner>@<id>/<name>@<id>:ref:<ref>."
  }
  assert {
    condition     = azurerm_federated_identity_credential.this["refs/heads/dev"].issuer == "https://token.actions.githubusercontent.com"
    error_message = "The issuer must be GitHub Actions' OIDC issuer."
  }
  assert {
    condition     = azurerm_federated_identity_credential.this["refs/heads/dev"].name == "github-heads-dev"
    error_message = "Credential name is derived from the ref."
  }
}

run "roles_stay_in_the_environment" {
  command = plan

  assert {
    condition     = azurerm_role_assignment.namespace.scope == "${var.cluster_id}/namespaces/bounteous-mack-onboard-qa"
    error_message = "The Kubernetes role must be scoped to the namespace, never the whole cluster."
  }
  assert {
    condition     = azurerm_role_assignment.namespace.role_definition_name == "Azure Kubernetes Service RBAC Admin"
    error_message = "Namespace role changed."
  }
  assert {
    condition     = azurerm_role_assignment.registry.scope == var.container_registry_id && azurerm_role_assignment.registry.role_definition_name == "Container Registry Repository Writer"
    error_message = "Registry role must be the ABAC repository role on this environment's registry."
  }
  assert {
    condition     = azurerm_role_assignment.cluster_user.scope == var.cluster_id && azurerm_role_assignment.cluster_user.role_definition_name == "Azure Kubernetes Service Cluster User Role"
    error_message = "Cluster role must be Cluster User Role on this environment's cluster."
  }
}

run "two_refs_two_credentials" {
  command = plan

  variables {
    refs = ["refs/heads/main", "refs/tags/v1.0.0"]
  }

  assert {
    condition     = azurerm_federated_identity_credential.this["refs/tags/v1.0.0"].name == "github-tags-v1-0-0"
    error_message = "Each ref gets its own credential, with a name Azure accepts (no dots or slashes)."
  }
}

run "accepts_the_default_subject_format" {
  command = plan

  variables {
    repository = "AccolitedigitalIndia/McKesson-Project-Onboarding"
  }

  assert {
    condition     = azurerm_federated_identity_credential.this["refs/heads/dev"].subject == "repo:AccolitedigitalIndia/McKesson-Project-Onboarding:ref:refs/heads/dev"
    error_message = "A repository without immutable subjects keeps GitHub's default format: repo:<owner>/<name>:ref:<ref>."
  }
}

run "refuses_a_half_immutable_repository" {
  command = plan

  variables {
    repository = "AccolitedigitalIndia@135004120/McKesson-Project-Onboarding"
  }

  expect_failures = [var.repository]
}

run "refuses_pull_request_refs" {
  command = plan

  variables {
    refs = ["refs/pull/1/merge"]
  }

  expect_failures = [var.refs]
}

run "refuses_wildcards" {
  command = plan

  variables {
    refs = ["refs/heads/*"]
  }

  expect_failures = [var.refs]
}

run "refuses_no_refs" {
  command = plan

  variables {
    refs = []
  }

  expect_failures = [var.refs]
}
