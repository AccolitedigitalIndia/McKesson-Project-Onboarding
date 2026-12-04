#!/usr/bin/env bash
# Runs one layer for one environment, the same way on a laptop (Git Bash) and in GitHub Actions.
#
#   bash infra/terraform/scripts/run-layer.sh <env> <layer> <plan|apply>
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
# (the backend.hcl check below), so adding UAT or prod needs no change here.
if ! [[ "$env_name" =~ ^[a-z][a-z0-9-]{1,14}$ ]]; then
  echo "invalid environment name '$env_name' (lower-case letters, digits and hyphens, e.g. dev or qa)" >&2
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
case "$layer" in
  10-foundation) var_files=(common foundation) ;;
  20-data) var_files=(common data) ;;
  30-cluster) var_files=(common cluster workloads) ;;
  *)
    echo "unknown layer '$layer' (10-foundation, 20-data or 30-cluster)" >&2
    exit 64
    ;;
esac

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

# One saved plan per environment (a layer folder serves dev and QA, so a shared name would let `apply qa`
# pick up dev's plan). The *.tfplan name is git-ignored: plans can hold sensitive values.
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
