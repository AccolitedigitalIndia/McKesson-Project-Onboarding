# infra/devops

Delivery assets for AKS: the Helm chart and per-environment values. The pipeline that uses them is
`bitbucket-pipelines.yml` at the repo root (Bitbucket only reads it there); each template is documented in
[docs/pipeline-templates.md](docs/pipeline-templates.md).

```
infra/devops/
  charts/onboarding/     Helm chart: bff-customer, web-customer, ingress, optional Key Vault + migration
  values/                non-secret, per-environment values: values-internal-dev.yaml (Bounteous internal
                         dev cluster, used first); add values-dev.yaml, values-qa.yaml, values-prod.yaml
                         as those environments are created
  docs/                  pipeline template reference
```

## What the chart does

- Deploys `bff-customer` (API, port 8000) and `web-customer` (nginx SPA, container port 8080, service port 80)
  with one Ingress. Resource names, labels and selectors match what is running on the dev cluster today.
- Registry and image tag are never in git: the pipeline passes `global.registry` and `global.imageTag`
  (the short commit SHA).
- Secrets are never in git. Either a pre-existing Kubernetes Secret (`bffCustomer.existingSecret`, used in dev
  today) or Azure Key Vault through the Secrets Store CSI driver and workload identity (`keyVault.enabled`).
- **Guard rails** (`templates/_helpers.tpl`): the render fails if `MOCK_AUTH` or `DEMO_MODE` is true outside
  `local|development|dev`, if the registry or tag is missing, if `ENVIRONMENT` is set by hand, or if Key Vault or
  migration settings are incomplete. The `helm-lint` pipeline step proves they still fail closed.
- Keep `bffCustomer.replicas` at 1: onboarding sessions live in memory and the rate limiter is per replica.

## Render and lint locally (no cluster needed)

```bash
cd infra/devops/charts/onboarding
helm lint . -f ../../values/values-internal-dev.yaml --set global.registry=example.azurecr.io --set global.imageTag=abc1234
helm template onboarding . -n onboard -f ../../values/values-internal-dev.yaml \
  --set global.registry=example.azurecr.io --set global.imageTag=abc1234
```

## Before the first deploy to the existing dev cluster

The dev cluster's `onboard` namespace was deployed with `kubectl apply`, so Helm does not own those objects and
`helm upgrade --install` will refuse to take them over. Pick one (both are cluster changes and need the
two-confirmation process):

1. **Adopt the existing objects** (keeps the same names and URLs). For the ConfigMap `bff-customer-config`, the
   Deployments `bff-customer` and `web-customer`, the Services of the same names, and the Ingress `onboard`:
   ```bash
   kubectl -n onboard label <kind>/<name> app.kubernetes.io/managed-by=Helm --overwrite
   kubectl -n onboard annotate <kind>/<name> meta.helm.sh/release-name=onboarding meta.helm.sh/release-namespace=onboard --overwrite
   ```
2. **Deploy into a new namespace** (for example `mckesson-onboarding-dev`) and switch traffic once healthy.

Also needed: a Kubernetes Secret named in `bffCustomer.existingSecret` must exist in the target namespace
(`bff-customer-env` exists in `onboard` today).

## Not done yet

- Bitbucket Deployments and variables, the self-hosted runner and its managed identity, and the Azure role
  assignments (see `.claude/plan/prerequisites.md`): the deploy steps cannot run until these exist.
- QA and prod values files, TLS and real DNS names, Key Vault wiring, a database for the API.
- Manifest schema validation (kubeconform) and a policy check in CI.
