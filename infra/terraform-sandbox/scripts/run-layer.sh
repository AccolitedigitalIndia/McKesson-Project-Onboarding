#!/usr/bin/env bash
# Runs one layer for one environment, the same way on a laptop (Git Bash) and in GitHub Actions.
#
#   bash infra/terraform-sandbox/scripts/run-layer.sh <env> <layer> <plan|apply>
#
# <env> is an environment (sandbox, later dev, qa) or a shared scope (nonprod): the folder under envs/.
# Layers 30, 40 and 50 are per environment; 10-shared-data and 20-edge are per scope (run them with nonprod).
#
#   plan   init + plan. Writes <env>.tfplan and plan.txt into the layer folder (both git-ignored). Read plan.txt.
#   apply  init + apply of the plan the last `plan` run saved for this environment. It does NOT plan again, so
#          what is applied is what was read. It refuses to run without that plan; Terraform itself refuses a
#          plan that the state has changed under since (re-run plan then).
#
# TF_PLAN_NO_LOCK=true skips the state lock. Only for the read-only identity that runs pull-request plans:
# it cannot take the lock, and a plan that is never applied does not need it.
# 00-bootstrap is not run by this script. It is run by hand (see layers/00-bootstrap/README.md).
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: $0 <env> <layer> <plan|apply>" >&2
  exit 64
fi
env_name=$1
layer=$2
action=$3

# The environment name becomes a folder and a file name (envs/<env>, <env>.tfplan): letters, digits and
# hyphens only, so it cannot point outside envs/. Which environments exist is decided by the envs/ folders
# (the backend.hcl check below), so adding dev, QA, stage or prod needs no change here.
if ! [[ "$env_name" =~ ^[a-z][a-z0-9-]{1,14}$ ]]; then
  echo "invalid environment name '$env_name' (lower-case letters, digits and hyphens, e.g. sandbox or nonprod)" >&2
  exit 64
fi

case "$action" in
  plan | apply) ;;
  *)
    echo "unknown action '$action' (plan or apply)" >&2
    exit 64
    ;;
esac

# Which settings files each layer reads, in order (a later file wins if both set something).
# "scope" is what the layer is run against: an environment, or a shared scope.
case "$layer" in
  10-shared-data) var_files=(common shared-data) ;;
  20-edge) var_files=(common edge) ;;
  30-network) var_files=(common network) ;;
  40-platform) var_files=(common platform) ;;
  50-cluster) var_files=(common cluster workloads) ;;
  *)
    echo "unknown layer '$layer' (10-shared-data, 20-edge, 30-network, 40-platform or 50-cluster)" >&2
    exit 64
    ;;
esac

# Shared layers belong to a scope (nonprod, prod), the others to an environment. Mixing them up would write the
# wrong state and read the wrong settings, so refuse it.
case "$layer" in
  10-shared-data | 20-edge) kind=scope ;;
  *) kind=environment ;;
esac
case "$env_name" in
  nonprod | prod) env_kind=scope ;;
  *) env_kind=environment ;;
esac
if [ "$kind" != "$env_kind" ]; then
  echo "layer '$layer' is per $kind, but '$env_name' is not: shared layers take nonprod or prod, the others take sandbox, dev, qa, ..." >&2
  exit 64
fi

# `pwd -W` gives a Windows path in Git Bash (terraform.exe needs one), plain `pwd` elsewhere.
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))
layer_dir="$root/layers/$layer"
env_dir="$root/envs/$env_name"

if [ ! -f "$env_dir/backend.hcl" ]; then
  echo "unknown environment '$env_name' (no envs/$env_name/backend.hcl)" >&2
  exit 64
fi

var_args=()
for f in "${var_files[@]}"; do
  var_args+=("-var-file=$env_dir/$f.tfvars")
done

lock_args=()
if [ "${TF_PLAN_NO_LOCK:-false}" = "true" ]; then
  lock_args=(-lock=false)
fi

# One saved plan per environment (a layer folder serves every environment, so a shared name would let
# `apply qa` pick up sandbox's plan). The *.tfplan name is git-ignored: plans can hold sensitive values.
plan_name="$env_name.tfplan"
plan_path="$layer_dir/$plan_name"

if [ "$action" = "apply" ] && [ ! -f "$plan_path" ]; then
  echo "no saved plan for $env_name / $layer ($plan_name). Run '$0 $env_name $layer plan', read plan.txt, then apply." >&2
  exit 65
fi

echo "== $env_name / $layer: init"
terraform -chdir="$layer_dir" init -input=false -reconfigure \
  -backend-config="$env_dir/backend.hcl" \
  -backend-config="key=$layer.tfstate"

if [ "$action" = "plan" ]; then
  echo "== $env_name / $layer: plan"
  terraform -chdir="$layer_dir" plan -input=false "${lock_args[@]}" "${var_args[@]}" -out="$plan_name"
  terraform -chdir="$layer_dir" show -no-color "$plan_name" >"$layer_dir/plan.txt"
  echo "== $env_name / $layer: plan saved to $plan_name. Read $layer_dir/plan.txt, then run: $0 $env_name $layer apply"
else
  plan_text=$(terraform -chdir="$layer_dir" show -no-color "$plan_name")
  echo "== $env_name / $layer: apply the saved plan (made $(date -r "$plan_path" '+%Y-%m-%d %H:%M' 2>/dev/null || echo 'at an unknown time'))"
  grep -E '^Plan:|^No changes' <<<"$plan_text" || true
  terraform -chdir="$layer_dir" apply -input=false "$plan_name"
fi
