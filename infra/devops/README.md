# infra/devops

Delivery assets for AKS: the Helm chart and per-environment values. GitHub Actions runs CI on every pull request
and push to `dev` and deploys the dev environment from `dev`; QA (and later stage and prod) is deployed on purpose
from the Actions tab. How it works, one-time setup and failure handling:
[docs/build-deploy-pipeline.md](docs/build-deploy-pipeline.md).

```
infra/devops/
  charts/onboarding/     Helm chart: bff-customer, web-customer, ingress, optional Key Vault + migration
  values/                non-secret, per-environment values: values-internal-dev.yaml (Bounteous internal
                         dev cluster, used first); values-customer-okta-dev.yaml (customer app with real
                         Okta sign-in, single host + HTTPS, namespace bounteous-mack-onboard-dev);
                         values-customer-okta-qa.yaml (customer app with real Okta sign-in on QA, the one QA deploys);
                         values-qa.yaml, values-dev.yaml (client dev) and values-prod.yaml are SKELETONS (see below)
  jobs/                  one-off Jobs run with kubectl: db-migrate, seed-customers, link-user, psql-check,
                         workflow-seed (the workflow definitions)
                         (image tag __TAG__ and email __EMAIL__ filled in at apply time; see each file)
  environments/          one <env>.conf per environment the pipeline deploys to (registry, cluster, namespace,
                         values file), and images.json (the images the pipeline builds)
  scripts/run-job.sh     run one of those Jobs against a registry and tag, wait, print its logs (CI and laptop)
  docs/                  build-deploy-pipeline.md (CI and deploys); pr-quality-gates.md (PR checks, rulesets,
                         CODEOWNERS); tls-certificate-dev.md (issue and renew the dev
                         HTTPS certificate for mck.dev-bounteous.com); internal-services-dev.md (Key Vault,
                         workload identities, user-service and invitation-service on dev); workflow-runner-dev.md
                         (the workflow runner on dev, by hand: its own release, values-workflow-dev.yaml)
```

## What the chart does

- Deploys `bff-customer` (API, port 8000) and `web-customer` (nginx SPA, container port 8080, service port 80)
  with one Ingress. Resource names, labels and selectors match what is running on the dev cluster today.
- Ingress layout: two hostnames (`ingress.hosts.web` / `ingress.hosts.api`), or ONE hostname
  (`ingress.singleHost`) where `/auth/*` and `/api/*` (prefix stripped) go to the API and everything else to the
  web app, like the Vite dev proxy. The cookie sign-in (Okta) needs the single-host layout: the sign-in screens
  call `/auth/*` on the web app's own origin. Build the web image with `VITE_API_BASE_URL=/api` for it.
- **Staff app** (off by default): `bff-internal` is an entry in `services` (Key Vault + its own workload identity, like
  `user-service`), `webInternal` is the SPA, and `internalIngress` gives them their own hostname (`/auth` and `/api`
  go to `bff-internal` unchanged, the rest to `web-internal`). Turn it on by layering
  `values/values-staff-dev.yaml` after the customer values file. The overlay is filled in (no `REPLACE-ME` left), so
  layering it deploys the staff app. It needs the `dev-staff-*` Key Vault secrets and `id-bff-internal-dev` to exist,
  and the host stays unreachable until its DNS record, TLS secret and Okta redirect URI exist. On dev it is installed as
  its own release (`onboarding-staff`, with the customer services switched off), so it cannot hold up the customer release.
- **Configurator-service** (off by default): `services.configurator-service` owns the `config` schema, except the three tables case-service writes for the onboarding settings (ADR-0013) (port 8010, internal only);
  `values/values-configurator-dev.yaml` is its own release (`onboarding-configurator`, in `EXTRA_RELEASES` of `dev.conf`; its
  identity and vault role exist, and it goes live when the push reaches `dev`). The workflow-runner and `bff-internal` call it (`CONFIGURATOR_SERVICE_URL`/`_TOKEN`); see
  `docs/workflow-runner-environments.md`.
- Registry and image tag are never in git: the pipeline passes `global.registry` and `global.imageTag`
  (the short commit SHA).
- Secrets are never in git. Either a pre-existing Kubernetes Secret (`bffCustomer.existingSecret`, used in dev
  today) or Azure Key Vault through the Secrets Store CSI driver and workload identity (`keyVault.enabled`).
- **Guard rails** (`templates/_helpers.tpl`): the render fails if the registry or tag is missing, if `ENVIRONMENT` is set by hand, or if Key Vault or
  migration settings are incomplete. The `helm-lint` pipeline step proves they still fail closed.
- Keep `bffCustomer.replicas` at 1: onboarding sessions live in memory and the rate limiter is per replica.

## Skeleton environments

`values-qa.yaml`, `values-dev.yaml` (client dev) and `values-prod.yaml` hold the intended shape (real auth, TLS, Key
Vault secrets, migration job) with `REPLACE-ME` markers where real values are unknown: hostnames, Key Vault name,
tenant ID and workload identity client ID. The chart **refuses to render** while any marker remains, so a skeleton
cannot be deployed by accident. Fill them in when each environment exists; the `helm-lint` step keeps checking them
(it passes `global.allowPlaceholders=true` only for linting, and asserts they are refused without it).

## Render and lint locally (no cluster needed)

```bash
cd infra/devops/charts/onboarding
helm lint . -f ../../values/values-internal-dev.yaml --set global.registry=example.azurecr.io --set-string global.imageTag=abc1234
helm template onboarding . -n onboard -f ../../values/values-internal-dev.yaml \
  --set global.registry=example.azurecr.io --set-string global.imageTag=abc1234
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

- The pipeline's Azure identities, role assignments and repository variables, per environment
  ([docs/build-deploy-pipeline.md](docs/build-deploy-pipeline.md), "One-time setup"): the deploys skip every run
  until then (CI needs none of it).
- Branch protection on `dev` (required review and the `pnpm verify` check, [docs/pr-quality-gates.md](docs/pr-quality-gates.md)):
  a **prerequisite** for turning on any deploy, because the deploy identities trust the branch and a manual deploy
  does not run CI.
- Stage and prod in the pipeline: they need a values file, an `environments/<env>.conf` and a protected `main`.
- QA and prod values files, TLS and real DNS names, Key Vault wiring, a database for the API.
- **Virus scan of customer documents (gate before production).** The code is in place
  (`services/mckesson-onboard-scan-service`, `charts/onboarding/templates/scan.yaml`), but no environment turns it
  on yet (`scan.enabled: false`). Still to do per environment: build and push the `scan-service` image in the
  pipeline, create the API key Secret (`scan.apiKeySecretName`), check the cluster enforces NetworkPolicy, then set
  `scan.enabled: true`. Until then an upload that would be stored is a 503. Do not set `documentStorage.accountUrl`
  in `values-prod.yaml` before the scan is on.
- Manifest schema validation (kubeconform) and a policy check in CI.
