# 50-cluster settings for sandbox: ONE cluster, two node pools, each in its own subnet.
#   frontend  system pool, snet-aks-frontend-sandbox: the cluster's own components + internet-facing pods (tier=frontend)
#   backend   user pool,   snet-aks-backend-sandbox:  internal-only pods (tier=backend)
# VM size D4as_v5, 4 vCPU 16 GB, about $10/month more for two nodes than dev and QA's D4als_v6 (that family has no vCPU quota left in Central India, and D4als_v7 had no capacity on 2026-12-18); Kubernetes pinned to dev's 1.36.4 (read from Azure 2026-12-16), so behaviour carries over.

cluster = {
  kubernetes_version = "1.36.4"
  sku_tier           = "Free"

  # AKS's default node resource group name here would be 86 characters (limit 80), so it is named explicitly.
  # Dev and QA use the default (MC_...), which fits their shorter names.
  node_resource_group_name = "rg-mckesson-onboarding-aksnodes-sandbox"

  # Kubernetes version and node OS upgrades both stay manual, as in dev and QA, until an upgrade policy is agreed.
  # "None" leaves nodes unpatched until someone upgrades them. "SecurityPatch" would apply OS fixes automatically,
  # but with one node per pool and 10 vCPUs of quota (an upgrade needs a surge node: 12) it could not run safely.
  # Revisit with a quota increase and a node OS maintenance window (modules/aks).
  automatic_upgrade_channel = null
  node_os_upgrade_channel   = "None"

  frontend_pool = {
    vm_size         = "Standard_D4as_v5"
    min_count       = 1
    max_count       = 1
    os_disk_size_gb = 128
    max_pods        = 110
  }

  backend_pool = {
    vm_size         = "Standard_D4as_v5"
    min_count       = 1
    max_count       = 1
    os_disk_size_gb = 128
    max_pods        = 30

    # No taint yet: pods choose the pool with a nodeSelector (tier=backend). A taint such as "tier=backend:NoSchedule"
    # would also keep every other pod off it, but needs a matching toleration in each Helm chart.
    taints = []
  }

  # Overlay ranges: they do not overlap the VNet (172.27.0.0/16) and are the same as dev's and QA's.
  pod_cidr       = "10.244.0.0/16"
  service_cidr   = "10.0.0.0/16"
  dns_service_ip = "10.0.0.10"

  # Pods see a changed Key Vault secret within 2 minutes, without a restart (mounted files only; env vars built
  # from a synced Kubernetes secret still need a pod restart).
  key_vault_secret_rotation_enabled = true

  # Azure Policy add-on: reports pods against the Kubernetes policies assigned to the subscription or this group
  # (none assigned yet; the admin team can assign e.g. the "Kubernetes cluster pod security baseline" initiative).
  azure_policy_enabled = true

  # Image Cleaner, weekly, as in dev.
  image_cleaner_enabled        = true
  image_cleaner_interval_hours = 168

  # One public entry point: no default Web App Routing controller (it would take an auto-assigned public IP). The
  # only ingress is the onboarding-static controller on the ingress IP (40-platform), applied by hand before the
  # first Helm install: infra/devops/cluster/sandbox-ingress-static-ip.yaml. The sandbox Helm values must set
  # ingress.className and internalIngress.className to onboarding-static. Dev and QA keep the default controller.
  default_nginx_controller = "None"

  # Empty = any address may reach the Kubernetes API (Entra ID RBAC still applies), as in dev and QA. To restrict it,
  # list the team's egress IPs, the jump host's outbound IP (terraform output jump_host, 40-platform) and the CI
  # runners'. Setting it without the CI runners breaks deployments.
  api_server_authorized_ip_ranges = []
}

# Alerts need alert_emails in platform.tfvars first.
alerts_enabled = false

# The GitHub deploy identity is created later, once the sandbox's deploy branch and namespace are agreed.
# When set, write repository as in GitHub's OIDC subject (immutable subjects, as dev and QA):
#   repository = "AccolitedigitalIndia@135004120/McKesson-Project-Onboarding@1463765083"
# Not a PostgreSQL administrator: Temporal's databases come from 10-shared-data, its role is made once by hand.
github_deploy = null
