# Temporal: running it (phase 8)

Status: **written, not run in a cluster.** The runner code (TLS, API key, tracing) is tested; the Helm values below
were never applied, because no cluster and no Docker were available. Treat them as a starting point for a person who
can run them.

## The decision that is still open: self-hosted or Temporal Cloud

| | Self-hosted (official Helm chart) | Temporal Cloud |
| --- | --- | --- |
| Who runs it | us: server pods, upgrades, backups, capacity | Temporal |
| Data | a PostgreSQL we own (histories hold ids only, ADR-0010) | histories held by Temporal (ids only) |
| Cost shape | AKS + a PostgreSQL + people time | per action, no servers |
| Network | in the cluster; mTLS between worker and server | public endpoint, mTLS or API key |
| Fits this repo | PostgreSQL Flexible Server and AKS already exist | needs a procurement and security review |

Recommendation: start self-hosted on the existing AKS and PostgreSQL Flexible Server (`values-temporal-server-dev.yaml`)
for dev and QA, and decide on Cloud for production with the numbers from the spike (history size, actions per case).
The runner supports both with settings only: `TEMPORAL_TLS` with certificate files (mutual TLS) for self-hosted, or
`TEMPORAL_TLS` with `TEMPORAL_API_KEY` for Cloud.

## What the runner does now (tested)

- `TEMPORAL_NAMESPACE` is one namespace per environment (`onboard-dev`, `onboard-qa`, `onboard-prod`).
- `TEMPORAL_TLS`, `TEMPORAL_TLS_CA_FILE`, `TEMPORAL_TLS_CERT_FILE`, `TEMPORAL_TLS_KEY_FILE`: mutual TLS.
  `TEMPORAL_API_KEY`: Cloud (a secret, never logged, hidden from the settings' repr).
- Trace context rides on every Temporal call (OpenTelemetry `TracingInterceptor`), so a case's workflow and its
  activities join the trace of the event that woke them. The log lines of an activity carry the case id.
- `TEMPORAL_UI_URL` puts a link to the case's run on the runner page.

## Still to do by a person with a cluster

1. Create the `temporal` and `temporal_visibility` databases and the `temporal` role on PostgreSQL (Terraform layer
   `20-data`; not written here because the server choice is open), and put the password in Key Vault.
2. Issue the server and client certificates (cert-manager or the existing CA), store them in Key Vault.
3. Put the three certificate secrets in Key Vault under the names in `values-workflow-temporal-dev.yaml`
   (`dev-temporal-ca`, `dev-temporal-client-cert`, `dev-temporal-client-key`). The chart already mounts every listed
   secret as a file under `/mnt/secrets-store`, so no chart change is needed.
4. Put the Temporal web UI behind the staff sign-in (oauth2-proxy or ingress auth). It must not be public.
5. Create the namespace per environment: `temporal operator namespace create onboard-dev --retention 7d`.
6. Pin the chart and image versions.
7. Run the Gate 1 tests (`itests/test_temporal_gate1.py`) against that server by setting `TEMPORAL_ADDRESS`.

## What the pipeline does (deploy.yml)

For an environment whose `.conf` has `TEMPORAL_VALUES` (dev today), `deploy.yml` runs, after the main release and before
the extra releases: `scripts/temporal-db.sh` (creates the Secret `temporal-db` if missing and runs
`jobs/temporal-db-setup.yaml`, only when `TEMPORAL_DB_ADMIN` names a PostgreSQL Entra administrator the pipeline can act
as; else that is a one-time manual step), then `releases.sh <env> temporal-deploy` (the pinned `temporal/temporal`
chart). After the extra releases, `releases.sh <env> temporal-check` fails the run unless the Temporal pods are ready,
the runner's Temporal namespace exists and the runner logged `temporal_worker_started`. `releases.sh <env> render`
(also run by CI) renders the Temporal chart with its values, so a chart or values change that no longer fits fails
before anything is deployed.

Still by hand: making the deploy identity a PostgreSQL Entra administrator (Terraform, `30-cluster`; not written, no
Terraform on the machine this was written on), and the certificates if TLS is turned on.
