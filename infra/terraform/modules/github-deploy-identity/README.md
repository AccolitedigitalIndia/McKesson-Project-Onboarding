# github-deploy-identity

**Status:** written, not run yet (no plan against Azure so far). Used by `layers/30-cluster` when
`github_deploy` is set in `envs/<env>/cluster.tfvars`.

The identity GitHub Actions deploys one environment as ([`.github/workflows/deploy.yml`](../../../../.github/workflows/deploy.yml)).
For one environment it creates:

1. a user-assigned managed identity `id-github-deploy-<env>`;
2. one federated credential per git ref listed: GitHub's OIDC token for
   `repo:<owner>/<name>:ref:<ref>` may act as the identity. Pull requests and other branches get a different
   subject and are refused. This stands in for GitHub Environments, which the repository does not have;
3. three role assignments, and nothing else:

| Role | Scope | For |
| --- | --- | --- |
| Container Registry Repository Writer | the registry | push images, check they exist (ABAC mode: AcrPush is not honoured) |
| Azure Kubernetes Service Cluster User Role | the cluster | `az aks get-credentials` |
| Azure Kubernetes Service RBAC Admin | the namespace only | the Helm release and the Jobs (the chart has a `SecretProviderClass`, which Writer does not cover) |

It cannot read Key Vault secrets, touch the database, other namespaces, the cluster's settings or the Terraform
state. Output: the client ID, for the GitHub repository variable `DEPLOY_CLIENT_ID_<ENV>`.

**More than one ref:** Azure refuses concurrent writes of federated credentials on the same identity, and Terraform
creates them in parallel, so an apply with two or more refs can fail at random with a conflict. Apply the layer with
`-parallelism=1` when adding or changing refs (or re-run the apply). Every environment uses one ref today.

If the GitHub organisation customises the OIDC subject claim, the subject format differs and sign-in fails with
`AADSTS70021` (no matching federated identity record); check with
`gh api repos/<owner>/<name>/actions/oidc/customization/sub`.
