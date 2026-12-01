#!/usr/bin/env bash
# Runs one layer for one environment, the same way on a laptop (Git Bash) and in GitHub Actions.
#
#   bash infra/terraform/scripts/run-layer.sh <env> <layer> <plan|apply>
#
#   plan   init + plan. Writes tfplan and plan.txt into the layer folder (both git-ignored).
#   apply  init + plan + apply of exactly that plan.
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

echo "== $env_name / $layer: init"
terraform -chdir="$layer_dir" init -input=false -reconfigure \
  -backend-config="$env_dir/backend.hcl" \
  -backend-config="key=$layer.tfstate"

echo "== $env_name / $layer: plan"
terraform -chdir="$layer_dir" plan -input=false "${lock_args[@]}" "${var_args[@]}" -out=tfplan
terraform -chdir="$layer_dir" show -no-color tfplan >"$layer_dir/plan.txt"

if [ "$action" = "apply" ]; then
  echo "== $env_name / $layer: apply"
  terraform -chdir="$layer_dir" apply -input=false tfplan
fi
