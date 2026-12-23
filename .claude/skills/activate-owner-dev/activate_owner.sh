#!/usr/bin/env bash
# Self-activate the PIM-eligible Owner role of the signed-in Azure user on the McKesson onboarding resource group of
# one environment. Usage: activate_owner.sh <dev|qa> [hours=6] ["justification"]
# Needs: az (signed in; `az login` first), python. Never prints tokens. Read the role back at the end.
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Git Bash must not rewrite /subscriptions/... paths

env_name=${1:?usage: activate_owner.sh <dev|qa> [hours] [justification]}
hours=${2:-6}
why=${3:-"Infrastructure and deploy work on the McKesson onboarding environment"}
case "$env_name" in dev | qa) ;; *) echo "environment must be dev or qa" >&2; exit 2 ;; esac
case "$hours" in '' | *[!0-9]*) echo "hours must be a whole number" >&2; exit 2 ;; esac

sub=${AZ_SUBSCRIPTION_ID:-$(az account list --query "[?name=='Bounteous Main'].id | [0]" -o tsv)}
[ -n "$sub" ] || { echo "subscription 'Bounteous Main' not found: run az login or set AZ_SUBSCRIPTION_ID" >&2; exit 1; }
rg="rg-mckesson-onboarding-account-$env_name"
scope="/subscriptions/$sub/resourceGroups/$rg"
owner="/subscriptions/$sub/providers/Microsoft.Authorization/roleDefinitions/8e3af657-a8ff-443c-a75c-2fe8c4bcb635"
uid=$(az ad signed-in-user show --query id -o tsv)
api="https://management.azure.com"

elig=$(az rest --method get \
  --url "$api/subscriptions/$sub/providers/Microsoft.Authorization/roleEligibilityScheduleInstances?api-version=2020-10-01&\$filter=asTarget()" -o json |
  python -c "
import sys, json
for i in json.load(sys.stdin)['value']:
    p = i['properties']
    if p['scope'] == '$scope' and p['expandedProperties']['roleDefinition']['displayName'] == 'Owner':
        print(p['roleEligibilityScheduleId']); break")
[ -n "$elig" ] || { echo "no eligible Owner role on $rg for the signed-in user" >&2; exit 1; }

id=$(python -c "import uuid; print(uuid.uuid4())")
body=$(python -c "import json; print(json.dumps({'properties': {'principalId': '$uid', 'roleDefinitionId': '$owner', 'requestType': 'SelfActivate', 'linkedRoleEligibilityScheduleId': '$elig', 'justification': '''$why''', 'scheduleInfo': {'expiration': {'type': 'AfterDuration', 'duration': 'PT${hours}H'}}}}))")
status=$(az rest --method put \
  --url "$api$scope/providers/Microsoft.Authorization/roleAssignmentScheduleRequests/$id?api-version=2020-10-01" \
  --body "$body" --query properties.status -o tsv)
echo "Owner on $rg for ${hours}h: $status"
