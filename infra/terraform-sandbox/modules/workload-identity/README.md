# workload-identity

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/50-cluster`, once per entry in `envs/<env>/workloads.tfvars`.

For one app it creates:

1. a user-assigned managed identity `id-<app>-<env>`;
2. a federated credential: the Kubernetes service account `<namespace>/<service_account>` on this cluster's OIDC
   issuer may act as the identity;
3. only the role assignments the entry lists (e.g. Key Vault Secrets User on the vault, Storage Blob Data
   Contributor on one container).

Output: the identity's client ID, for the Helm chart's `workloadIdentityClientId`.
