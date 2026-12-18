#!/usr/bin/env bash
# Prepares Temporal's PostgreSQL side for one environment, from the pipeline (or a laptop with a kubeconfig):
#   1. the Secret temporal-db (the role's password), created with a random value when it does not exist yet;
#   2. the Job infra/devops/jobs/temporal-db-setup.yaml (role, databases, grants; every statement checks first, so
#      running it again changes nothing), signed in to PostgreSQL as the Microsoft Entra administrator named by
#      TEMPORAL_DB_ADMIN in infra/devops/environments/<env>.conf, with a short-lived token of the current az session.
# Nothing when TEMPORAL_VALUES (no Temporal here) or TEMPORAL_DB_ADMIN (a one-time manual step: see the header of the
# job file) is empty. The token Secret and the Job are deleted at the end, also when the Job failed.
#
#   NAMESPACE=bounteous-mack-onboard-dev infra/devops/scripts/temporal-db.sh dev
set -euo pipefail

env=${1:?usage: $0 <env>}
: "${NAMESPACE:?}"
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
conf="$root/infra/devops/environments/${env}.conf"
if ! [[ "$env" =~ ^[a-z]+$ ]] || [ ! -f "$conf" ]; then
  echo "error: unknown environment '$env'" >&2
  exit 2
fi
set -a
# shellcheck disable=SC1090
source <(tr -d '\r' <"$conf") # trusted: a file in this repository
set +a

if [ -z "${TEMPORAL_VALUES:-}" ]; then
  echo "::notice::No Temporal in $env: nothing to prepare."
  exit 0
fi
if [ -z "${TEMPORAL_DB_ADMIN:-}" ]; then
  echo "::notice::TEMPORAL_DB_ADMIN is empty in $env.conf: Temporal's role and databases are a one-time manual step (infra/devops/jobs/temporal-db-setup.yaml)."
  exit 0
fi
# The name goes into a manifest: nothing but a sign-in name.
if ! [[ "$TEMPORAL_DB_ADMIN" =~ ^[A-Za-z0-9._@-]+$ ]]; then
  echo "::error::TEMPORAL_DB_ADMIN is not a sign-in name."
  exit 1
fi

if ! kubectl -n "$NAMESPACE" get secret temporal-db >/dev/null 2>&1; then
  kubectl -n "$NAMESPACE" create secret generic temporal-db --from-literal=password="$(openssl rand -hex 24)" >/dev/null
  echo "created the Secret temporal-db"
fi

cleanup() {
  kubectl -n "$NAMESPACE" delete job temporal-db-setup --ignore-not-found >/dev/null 2>&1 || true
  kubectl -n "$NAMESPACE" delete secret temporal-admin-token --ignore-not-found >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup

token=$(az account get-access-token --resource-type oss-rdbms --query accessToken -o tsv)
echo "::add-mask::$token"
kubectl -n "$NAMESPACE" create secret generic temporal-admin-token --from-literal=token="$token" >/dev/null

if ! [[ "${TEMPORAL_DB_HOST:-}" =~ ^[A-Za-z0-9.-]+$ ]]; then
  echo "::error::TEMPORAL_DB_HOST is not set (or not a host name) in $env.conf."
  exit 1
fi

sed -e "s|<the admin's sign-in name>|$TEMPORAL_DB_ADMIN|" -e "s|<the server host>|$TEMPORAL_DB_HOST|" "$root/infra/devops/jobs/temporal-db-setup.yaml" |
  kubectl -n "$NAMESPACE" apply -f -
if kubectl -n "$NAMESPACE" wait --for=condition=complete job/temporal-db-setup --timeout=240s; then
  kubectl -n "$NAMESPACE" logs job/temporal-db-setup | tail -8
else
  kubectl -n "$NAMESPACE" logs job/temporal-db-setup | tail -20 || true
  echo "::error::the Temporal database setup Job failed"
  exit 1
fi
