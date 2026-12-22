#!/usr/bin/env bash
# Writes the two Key Vault secrets the case service needs (dev or QA) and never prints a key:
#   <env>-workflow-runner-case-service-token   the workflow runner's own key (CASE_SERVICE_TOKEN of the runner)
#   <env>-case-service-tokens                  JSON {"workflow-runner": "<the same key>"} (CASE_SERVICE_TOKENS of case-service)
# Nothing is overwritten: a secret that exists stays. If only one exists, the other is made from it so the two always agree.
#
#   create-case-service-secrets.sh <dev|qa>
#
# Needs: az, signed in, a network the vault's firewall allows (the Key Vault answers ForbiddenByFirewall otherwise) and the
# "Key Vault Secrets Officer" (or Administrator) role. Rotation needs both sides restarted together; delete both secrets
# first to make new keys. The runner's key at user-service (<env>-workflow-runner-user-service-token) is not made here.
set -euo pipefail
export MSYS_NO_PATHCONV=1

env_name=${1:?usage: create-case-service-secrets.sh <dev|qa>}
case "$env_name" in dev) vault=kv-mckesson-dev01 ;; qa) vault=kv-mckesson-onboard-qa ;; *) echo "environment must be dev or qa" >&2; exit 2 ;; esac
runner_secret="$env_name-workflow-runner-case-service-token"
service_secret="$env_name-case-service-tokens"

exists() { az keyvault secret show --vault-name "$vault" -n "$1" --query id -o tsv >/dev/null 2>&1; }
file=$(mktemp)
trap 'rm -f "$file"' EXIT # the JSON goes through a file: az on Windows mangles quotes in --value

has_runner=false; has_service=false
exists "$runner_secret" && has_runner=true
exists "$service_secret" && has_service=true

if $has_runner && $has_service; then
  echo "ok: both secrets exist in $vault (nothing changed)"
  exit 0
fi

if $has_runner; then
  key=$(az keyvault secret show --vault-name "$vault" -n "$runner_secret" --query value -o tsv)
else
  key=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
  printf '%s' "$key" >"$file"
  az keyvault secret set --vault-name "$vault" -n "$runner_secret" --file "$file" --encoding utf-8 -o none
  echo "created: $runner_secret"
fi

if ! $has_service; then
  KEY="$key" python -c "import json, os; print(json.dumps({'workflow-runner': os.environ['KEY']}), end='')" >"$file"
  az keyvault secret set --vault-name "$vault" -n "$service_secret" --file "$file" --encoding utf-8 -o none
  echo "created: $service_secret"
fi
unset key
