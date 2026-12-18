# 30-cluster settings for dev: the rebuilt cluster aks-mckesson-onboarding-dev-01 in snet-aks-dev, next to
# the current aks-mckesson-onboarding-dev. Values copied from the current cluster (read 2026-11-30).
#
# Before the first apply of this layer in dev:
#   - 10-foundation: add the Microsoft.KeyVault and Microsoft.Storage service endpoints to the aks subnet,
#     allow it in the Key Vault firewall (key_vault_allowed_subnets = ["aks"]), and set
#     ingress_public_ip_enabled = true in common.tfvars;
#   - fill cluster_access below.

cluster = {
  kubernetes_version = "1.36"
  sku_tier           = "Free"

  # The current cluster has no automatic upgrades (channel none, node OS channel None). Left at that until
  # an upgrade policy and maintenance window are agreed.
  automatic_upgrade_channel = null
  node_os_upgrade_channel   = "None"

  system_pool = {
    vm_size         = "Standard_D4als_v6"
    min_count       = 1
    max_count       = 1
    os_disk_size_gb = 128
    max_pods        = 110
  }

  user_pool = {
    vm_size         = "Standard_D4als_v6"
    min_count       = 1
    max_count       = 1
    os_disk_size_gb = 128
    max_pods        = 30
  }

  # The current cluster's ranges. They do not overlap the VNet (172.28.0.0/16).
  pod_cidr       = "10.244.0.0/16"
  service_cidr   = "10.0.0.0/16"
  dns_service_ip = "10.0.0.10"

  key_vault_secret_rotation_enabled = false
}

# Entra groups that may use the cluster (group object IDs; never named people). Today's cluster grants
# access to people one by one. Plans fail until this has an entry. Example:
#   dev-contributors = {
#     principal_id = "<object ID of SG-McKesson-Dev-Contributors>"
#     role         = "Azure Kubernetes Service RBAC Cluster Admin"
#   }
cluster_access = {}

# The identity GitHub Actions deploys dev as (id-github-deploy-dev; .github/workflows/deploy.yml): every push to
# dev. Created with the rebuilt cluster, so it has rights on aks-mckesson-onboarding-dev-01, not the current
# cluster; at the cutover, set CLUSTER in infra/devops/environments/dev.conf to the new name.
# repository is written as it appears in the OIDC subject (immutable subjects: owner and repo ids), as for QA.
github_deploy = {
  repository = "AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083"
  refs       = ["refs/heads/dev"]
  namespace  = "bounteous-mack-onboard-dev"

  # So the pipeline can create Temporal's role and databases (infra/devops/scripts/temporal-db.sh). After the apply,
  # set TEMPORAL_DB_ADMIN in infra/devops/environments/dev.conf to this identity's name.
  postgresql_admin = true
}
