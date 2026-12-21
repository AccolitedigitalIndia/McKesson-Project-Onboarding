# 30-cluster settings for QA: aks-mckesson-onboarding-qa in snet-aks-qa. Same as dev's cluster
# (envs/dev/cluster.tfvars) until an upgrade policy and sizes for QA are agreed.

cluster = {
  kubernetes_version = "1.36"
  sku_tier           = "Free"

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

  # They do not overlap the VNet (172.29.0.0/16).
  pod_cidr       = "10.244.0.0/16"
  service_cidr   = "10.0.0.0/16"
  dns_service_ip = "10.0.0.10"

  key_vault_secret_rotation_enabled = false
}

# Entra groups that may use the cluster (group object IDs; never named people).
cluster_access = {
  qa-contributors = {
    principal_id = "ee3eec5b-3dce-466a-a0e2-055e4cb1d0f0" # SG-McKesson-QA-Contributors
    role         = "Azure Kubernetes Service RBAC Cluster Admin"
  }
}

# The identity GitHub Actions deploys QA as (id-github-deploy-qa; .github/workflows/deploy.yml). QA is deployed
# by .github/workflows/qa-pipeline.yml on every push to the qa-release branch (a merged pull request from dev), so only
# refs/heads/qa-release may use it (same as ALLOWED_REF in infra/devops/environments/qa.conf). After the apply, `terraform output github_deploy_variables` lists the
# GitHub repository variables to set.
# repository is written as it appears in the OIDC subject: this repository uses GitHub's immutable subjects
# (owner and repo ids), and Entra ID matches the subject exactly.
github_deploy = {
  repository = "AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083"
  refs       = ["refs/heads/qa-release"]
  namespace  = "bounteous-mack-onboard-qa"
}
