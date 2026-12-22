#!/usr/bin/env bash
# One command for the Azure side of the case service in dev or QA: the workload identity (with its Key Vault role), then
# the two Key Vault secrets, with this machine allowed on the vault only while they are written.
#
#   setup-case-service.sh <dev|qa> [--no-firewall]
#
# --no-firewall: this machine is already allowed on the vault (a network on the allowlist), so do not touch its rules.
# Steps (each safe to run again; nothing existing is overwritten and no key is printed):
#   1. create-workload-identity.sh <env> case-service   -> prints the client ID for services.case-service in
#                                                          infra/devops/values/values-customer-okta-<env>.yaml
#   2. create-case-service-secrets.sh <env>             -> <env>-workflow-runner-case-service-token, <env>-case-service-tokens
# Needs Owner on the environment's resource group first (skills activate-owner-dev / activate-owner-qa) and az signed in.
set -euo pipefail

env_name=${1:?usage: setup-case-service.sh <dev|qa> [--no-firewall]}
mode=${2:-}
case "$env_name" in dev | qa) ;; *) echo "environment must be dev or qa" >&2; exit 2 ;; esac
case "$mode" in '' | --no-firewall) ;; *) echo "unknown option $mode" >&2; exit 2 ;; esac
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

echo "== $env_name: workload identity"
bash "$here/create-workload-identity.sh" "$env_name" case-service

echo "== $env_name: Key Vault secrets"
if [ "$mode" = "--no-firewall" ]; then
  bash "$here/create-case-service-secrets.sh" "$env_name"
else
  bash "$here/vault-temporary-access.sh" "$env_name" -- bash "$here/create-case-service-secrets.sh" "$env_name"
fi
echo "== $env_name: done. The client ID above goes into values-customer-okta-$env_name.yaml (services.case-service)."
