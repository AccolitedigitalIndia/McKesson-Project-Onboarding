# container-registry

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/10-foundation`.

Built-in standards: admin user off, anonymous pull off, the same repository-permissions mode (ABAC) as dev's
registry, and diagnostic settings to Log Analytics. Pull access for a cluster is a
`Container Registry Repository Reader` role assignment made in `layers/30-cluster`. With ABAC mode on, the classic
`AcrPull` role is not honoured.
