#!/usr/bin/env bash
# Creates (or finds) the workload identity of one service in dev or QA, what Terraform's workload-identity module makes:
# the user-assigned identity id-<service>-<env>, a federated credential for the service account, and the
# "Key Vault Secrets User" role on the environment's vault. Safe to run twice. Prints the client ID, which goes into
# services.<service>.workloadIdentityClientId in the values file.
#
#   create-workload-identity.sh <dev|qa> <service> [service-account=<service>]
#
# Needs: az, signed in (`az login`), Owner (or Contributor + User Access Administrator) on the environment's resource
# group (see the activate-owner-dev / activate-owner-qa skills). Changes Azure only: add the same service to
# infra/terraform/envs/<env>/workloads.tfvars (the record Terraform imports later, infra/terraform/README.md).
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Git Bash must not rewrite /subscriptions/... paths

env_name=${1:?usage: create-workload-identity.sh <dev|qa> <service> [service-account]}
service=${2:?usage: create-workload-identity.sh <dev|qa> <service> [service-account]}
account=${3:-$service}
case "$env_name" in dev) vault=kv-mckesson-dev01 ;; qa) vault=kv-mckesson-onboard-qa ;; *) echo "environment must be dev or qa" >&2; exit 2 ;; esac
case "$service" in *[!a-z0-9-]* | '') echo "service must be lowercase letters, digits and dashes" >&2; exit 2 ;; esac

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck disable=SC1090
source "$here/../environments/$env_name.conf" # RESOURCE_GROUP, CLUSTER, NAMESPACE

sub=${AZ_SUBSCRIPTION_ID:-$(az account list --query "[?name=='Bounteous Main'].id | [0]" -o tsv)}
[ -n "$sub" ] || { echo "subscription 'Bounteous Main' not found: run az login or set AZ_SUBSCRIPTION_ID" >&2; exit 1; }
identity="id-$service-$env_name"
credential="$NAMESPACE-$account" # the name the Terraform module gives it

if az identity show --subscription "$sub" -g "$RESOURCE_GROUP" -n "$identity" >/dev/null 2>&1; then
  echo "ok: identity $identity exists"
else
  az identity create --subscription "$sub" -g "$RESOURCE_GROUP" -n "$identity" -o none
  echo "created: identity $identity"
fi
client_id=$(az identity show --subscription "$sub" -g "$RESOURCE_GROUP" -n "$identity" --query clientId -o tsv)
principal_id=$(az identity show --subscription "$sub" -g "$RESOURCE_GROUP" -n "$identity" --query principalId -o tsv)

issuer=$(az aks show --subscription "$sub" -g "$RESOURCE_GROUP" -n "$CLUSTER" --query oidcIssuerProfile.issuerUrl -o tsv)
[ -n "$issuer" ] || { echo "the cluster $CLUSTER has no OIDC issuer" >&2; exit 1; }
subject="system:serviceaccount:$NAMESPACE:$account"
have=$(az identity federated-credential list --subscription "$sub" -g "$RESOURCE_GROUP" --identity-name "$identity" \
  --query "[?subject=='$subject' && issuer=='$issuer'].name | [0]" -o tsv)
if [ -n "$have" ]; then
  echo "ok: federated credential for $subject exists ($have)"
else
  az identity federated-credential create --subscription "$sub" -g "$RESOURCE_GROUP" --identity-name "$identity" \
    -n "$credential" --issuer "$issuer" --subject "$subject" --audiences api://AzureADTokenExchange -o none
  echo "created: federated credential $credential"
fi

# explicit group: a default group in `az configure` must not decide which vault is found (dev and QA vaults sit in their own groups)
vault_id=$(az keyvault show --subscription "$sub" -g "$RESOURCE_GROUP" -n "$vault" --query id -o tsv)
role="Key Vault Secrets User"
if [ -n "$(az role assignment list --subscription "$sub" --assignee "$principal_id" --scope "$vault_id" --role "$role" --query "[0].id" -o tsv)" ]; then
  echo "ok: $role on $vault exists"
else
  az role assignment create --subscription "$sub" --assignee-object-id "$principal_id" --assignee-principal-type ServicePrincipal \
    --role "$role" --scope "$vault_id" -o none
  echo "created: $role on $vault"
fi

echo "client ID of $identity: $client_id"
