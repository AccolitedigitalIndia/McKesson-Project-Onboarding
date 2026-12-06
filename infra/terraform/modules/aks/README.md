# aks

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/30-cluster`.

Built-in standards, matching dev's cluster where it already does them right:

- nodes in **our** subnet (never an AKS-managed VNet), Azure CNI overlay + Calico;
- the cluster's own user-assigned identity, given Network Contributor on the subnet **before** the cluster is created;
- Entra ID RBAC, local accounts off, OIDC issuer + workload identity on;
- add-ons: Key Vault Secrets Store CSI driver, Web App Routing (nginx), Container Insights to Log Analytics
  (its data collection rule is created here, with managed-identity auth);
- image pulls: the kubelet identity gets `Container Registry Repository Reader` on the registry (ABAC mode);
- VMSS node pools (system + user) with autoscale limits from tfvars;
- upgrade channels from tfvars (dev's current cluster has none; a policy and maintenance window are not agreed yet);
- cluster access granted to Entra groups, never to named people (`cluster_access`; plans fail while it is empty,
  since local accounts are off and nobody could use the cluster).

The ingress uses the static public IP from `layers/10-foundation`. Pointing the ingress controller at it is a
small in-cluster object, owned by Helm.
