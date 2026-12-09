# The identity GitHub Actions deploys one environment as (.github/workflows/deploy.yml): a user-assigned managed
# identity that GitHub's OIDC tokens for the listed git refs may act as, with only what a deploy needs.
# No secret exists anywhere: the workflow exchanges its short-lived GitHub token for an Azure one.

resource "azurerm_user_assigned_identity" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

# One per git ref. GitHub Environments are not available on the repository, so the ref IS the gate: a pull
# request or any other branch gets a token with a different subject, which Entra ID refuses.
# Azure rejects concurrent federated-credential writes on one identity, and for_each creates them in parallel: with
# more than one ref, apply with -parallelism=1 (README). Every environment uses one ref today.
resource "azurerm_federated_identity_credential" "this" {
  for_each = toset(var.refs)

  # Credential names allow only letters, digits, "-" and "_": refs/heads/dev -> github-heads-dev.
  name                      = "github-${replace(trimprefix(each.value, "refs/"), "/[^A-Za-z0-9_-]/", "-")}"
  user_assigned_identity_id = azurerm_user_assigned_identity.this.id
  audience                  = ["api://AzureADTokenExchange"]
  issuer                    = "https://token.actions.githubusercontent.com"
  subject                   = "repo:${var.repository}:ref:${each.value}"
}

# Push images and check they exist. The registry is in ABAC mode (modules/container-registry), where AcrPush is
# not honoured.
resource "azurerm_role_assignment" "registry" {
  scope                = var.container_registry_id
  role_definition_name = "Container Registry Repository Writer"
  principal_id         = azurerm_user_assigned_identity.this.principal_id
  principal_type       = "ServicePrincipal"
}

# Fetch a kubeconfig (az aks get-credentials). Grants nothing inside Kubernetes by itself.
resource "azurerm_role_assignment" "cluster_user" {
  scope                = var.cluster_id
  role_definition_name = "Azure Kubernetes Service Cluster User Role"
  principal_id         = azurerm_user_assigned_identity.this.principal_id
  principal_type       = "ServicePrincipal"
}

# The Helm release and the one-off Jobs, in the app's namespace only. Admin rather than Writer: the chart creates
# a SecretProviderClass (a custom resource), which Writer does not cover.
resource "azurerm_role_assignment" "namespace" {
  scope                = "${var.cluster_id}/namespaces/${var.namespace}"
  role_definition_name = "Azure Kubernetes Service RBAC Admin"
  principal_id         = azurerm_user_assigned_identity.this.principal_id
  principal_type       = "ServicePrincipal"
}
