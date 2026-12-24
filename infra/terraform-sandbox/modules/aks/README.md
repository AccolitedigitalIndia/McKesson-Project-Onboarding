# aks

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/50-cluster`.

Built-in standards:

- node pools in **our** subnets (one per pool: the system pool `frontend`, a user pool `backend`), never an
  AKS-managed VNet; Azure CNI Overlay + Calico; explicit node resource group name when the default would be too long;
- the cluster's own user-assigned identity, given Network Contributor on the subnets (and on the ingress IP)
  **before** the cluster is created;
- Entra ID RBAC, local accounts off, OIDC issuer + workload identity on;
- add-ons: Key Vault Secrets Store CSI driver (optional secret rotation), Azure Policy (optional), Image Cleaner
  (optional, interval from tfvars), Container Insights to Log Analytics (its data collection rule is created here,
  with managed-identity auth);
- Web App Routing (nginx) with `default_nginx_controller` from tfvars: `None` in sandbox, so there is no default
  controller with an auto-assigned public IP; the ingress controller on the static IP is a small in-cluster object
  (`infra/devops/cluster/sandbox-ingress-static-ip.yaml`);
- Kubernetes audit log (`kube-audit-admin`) to Log Analytics (`diagnostics_enabled`);
- API server IP allow-list from tfvars (empty = no restriction; Entra ID RBAC still applies);
- image pulls: the kubelet identity gets `Container Registry Repository Reader` on the registry (ABAC mode);
- Kubernetes version, SKU tier, autoscale limits and upgrade channels from tfvars (upgrades are manual until a
  policy and maintenance window are agreed).
