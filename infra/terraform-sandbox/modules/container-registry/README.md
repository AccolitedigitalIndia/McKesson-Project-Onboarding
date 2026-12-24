# container-registry

**Status:** applied in sandbox (24 Dec 2026); a fresh plan shows no changes. Used by `layers/40-platform`.

Built-in standards: admin user off, anonymous pull off, repository-permissions mode (ABAC, as dev's registry), and
diagnostic settings to Log Analytics. Pull access for the cluster is a `Container Registry Repository Reader` role
assignment made by `modules/aks`. With ABAC mode on, the classic `AcrPull` role is not honoured.
