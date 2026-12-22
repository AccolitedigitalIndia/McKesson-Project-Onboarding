#!/usr/bin/env bash
# Runs a command while this machine's public IP is allowed on the environment's Key Vault, then removes the rule again
# (also when the command fails or is interrupted). The vault's firewall is default-deny; the team's allowlist is in
# infra/terraform (foundation.tfvars), so this is a temporary rule for one IP, never kept.
#
#   vault-temporary-access.sh <dev|qa> -- <command> [args...]
#   MY_IP=203.0.113.7 vault-temporary-access.sh dev -- bash infra/devops/scripts/create-case-service-secrets.sh dev
#
# Needs: az, signed in, a role that may change the vault's network rules (Owner or Key Vault Administrator on the
# environment's resource group: see the activate-owner-dev / activate-owner-qa skills) and curl (to read the public IP, or
# set MY_IP). A rule for the same IP that already exists is left exactly as it is (and not removed). Prints no secret.
set -euo pipefail
export MSYS_NO_PATHCONV=1

env_name=${1:?usage: vault-temporary-access.sh <dev|qa> -- <command> [args...]}
shift
[ "${1:-}" = "--" ] && shift
[ "$#" -gt 0 ] || { echo "no command given" >&2; exit 2; }
case "$env_name" in dev) vault=kv-mckesson-dev01 ;; qa) vault=kv-mckesson-onboard-qa ;; *) echo "environment must be dev or qa" >&2; exit 2 ;; esac

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck disable=SC1090
source "$here/../environments/$env_name.conf" # RESOURCE_GROUP
sub=${AZ_SUBSCRIPTION_ID:-$(az account list --query "[?name=='Bounteous Main'].id | [0]" -o tsv)}
[ -n "$sub" ] || { echo "subscription 'Bounteous Main' not found: run az login or set AZ_SUBSCRIPTION_ID" >&2; exit 1; }

ip=${MY_IP:-$(curl -fsS --max-time 15 https://api.ipify.org)}
[[ "$ip" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || { echo "could not read a public IPv4 address (set MY_IP)" >&2; exit 1; }

existing=$(az keyvault show --subscription "$sub" -g "$RESOURCE_GROUP" -n "$vault" \
  --query "length(properties.networkAcls.ipRules[?value=='$ip/32' || value=='$ip'])" -o tsv)
added=false
cleanup() {
  if $added; then
    az keyvault network-rule remove --subscription "$sub" -g "$RESOURCE_GROUP" -n "$vault" --ip-address "$ip/32" -o none &&
      echo "removed the temporary rule for this machine from $vault"
  fi
}
trap cleanup EXIT

if [ "$existing" = "0" ]; then
  az keyvault network-rule add --subscription "$sub" -g "$RESOURCE_GROUP" -n "$vault" --ip-address "$ip/32" -o none
  added=true
  echo "added a temporary rule for this machine to $vault"
else
  echo "this machine is already allowed on $vault (rule left as it is)"
fi

# The rule takes a short while to apply.
for _ in 1 2 3 4 5 6 7 8; do
  if az keyvault secret list --vault-name "$vault" --maxresults 1 -o none 2>/dev/null; then ready=true; break; fi
  ready=false
  sleep 15
done
$ready || { echo "the vault still refuses this machine" >&2; exit 1; }

"$@"
