#!/usr/bin/env bash
# The Helm releases of one environment: the main release (`onboarding`, from VALUES_FILE) and the extra ones named in
# EXTRA_RELEASES in infra/devops/environments/<env>.conf. Used by .github/workflows/{ci,deploy}.yml; works the same from
# a laptop (bash or Git Bash, with helm, yq and jq installed).
#
#   releases.sh <env> render           render every release without a cluster; fails on the first that does not
#   releases.sh <env> services         JSON array of the services every release enables (what images are needed)
#   releases.sh <env> deploy-extra     helm upgrade --install every EXTRA release, all at once (needs REGISTRY, TAG,
#                                      NAMESPACE, a kubeconfig); the main release is deployed by deploy.yml itself
#
# EXTRA_RELEASES is a space-separated list of <release>=<values file>[,<values file>...]; the files are layered in
# order (later wins), exactly as `helm -f a -f b` does:
#   EXTRA_RELEASES="onboarding-staff=values-customer-okta-dev.yaml,values-staff-dev.yaml,values-customer-parts-off.yaml"
# Paths are relative to infra/devops/values/.
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 <env> render|services|deploy-extra" >&2
  exit 2
fi
env=$1 mode=$2
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
cd "$root"
conf="infra/devops/environments/${env}.conf"
if ! [[ "$env" =~ ^[a-z]+$ ]] || [ ! -f "$conf" ]; then
  echo "error: unknown environment '$env': there is no $conf" >&2
  exit 2
fi
set -a
# shellcheck disable=SC1090
source <(tr -d '\r' <"$conf") # trusted: a file in this repository (CR stripped: a Windows checkout may have CRLF)
set +a

chart=infra/devops/charts/onboarding
values_dir=infra/devops/values
main_release=${RELEASE:-onboarding}

# Prints "<release> <file>[ <file>...]" for the main release, then one line per extra release.
releases() {
  echo "$main_release $VALUES_FILE"
  local spec name files f line
  for spec in ${EXTRA_RELEASES:-}; do
    name=${spec%%=*}
    files=${spec#*=}
    if [ "$name" = "$spec" ] || [ -z "$name" ] || [ -z "$files" ]; then
      echo "error: EXTRA_RELEASES entry '$spec' is not <release>=<file>[,<file>...]" >&2
      exit 1
    fi
    line=$name
    IFS=',' read -ra parts <<<"$files"
    for f in "${parts[@]}"; do
      if [ ! -f "$values_dir/$f" ]; then
        echo "error: EXTRA_RELEASES: $values_dir/$f does not exist" >&2
        exit 1
      fi
      line="$line $values_dir/$f"
    done
    echo "$line"
  done
}

# -f flags for the files of a release line (everything after the release name).
file_flags() {
  local f
  for f in "$@"; do printf '%s\n' -f "$f"; done
}

case "$mode" in
  render)
    status=0
    while read -r name files; do
      # shellcheck disable=SC2086
      mapfile -t flags < <(file_flags $files)
      if out=$(helm template "$name" "$chart" -n "${NAMESPACE:-ns}" "${flags[@]}" \
        --set global.registry=example.azurecr.io --set global.imageTag=0000000 </dev/null 2>&1 >/dev/null); then
        echo "ok: release $name renders ($files)"
      else
        echo "::error::release $name does not render: ${out//$'\n'/ }"
        status=1
      fi
    done < <(releases)
    exit $status
    ;;

  services)
    # The services each release enables, after layering its files (maps merge, later files win), plus web-internal when
    # webInternal.enabled (a static site, not under "services:"). One list for all releases, without duplicates.
    all='[]'
    while read -r name files; do
      # shellcheck disable=SC2086
      names=$(yq eval-all -o=json -I=0 '. as $i ireduce ({}; . * $i)
        | ((.services // {}) | to_entries | map(select(.value.enabled == true)) | map(.key))
          + (if .webInternal.enabled == true then ["web-internal"] else [] end)' $files </dev/null)
      all=$(jq -c --argjson a "$all" --argjson b "$names" -n '$a + $b | unique' </dev/null)
    done < <(releases)
    echo "$all"
    ;;

  deploy-extra)
    : "${REGISTRY:?}" "${TAG:?}" "${NAMESPACE:?}"
    # The extra releases are independent (own Helm release, own deployments), so they roll out together: the step
    # takes as long as the slowest, not the sum. Each writes to its own log, printed in its own group afterwards so
    # the output stays readable; the step fails if any of them failed, after all have finished.
    logdir=$(mktemp -d)
    trap 'rm -rf "$logdir"' EXIT
    first=true
    declare -A pids=()
    while read -r name files; do
      if $first; then first=false; continue; fi # the main release is deployed by the workflow
      # shellcheck disable=SC2086
      mapfile -t flags < <(file_flags $files)
      helm upgrade --install "$name" "$chart" -n "$NAMESPACE" "${flags[@]}" \
        --set global.registry="$REGISTRY" --set global.imageTag="$TAG" \
        --wait --timeout 10m </dev/null >"$logdir/$name.log" 2>&1 &
      pids[$name]=$!
    done < <(releases)
    failed=0
    for name in "${!pids[@]}"; do
      if wait "${pids[$name]}"; then status=ok; else status=FAILED; failed=1; fi
      echo "::group::helm upgrade --install $name ($status)"
      cat "$logdir/$name.log"
      echo "::endgroup::"
      if [ "$status" = FAILED ]; then echo "::error::release $name failed"; fi
    done
    exit "$failed"
    ;;

  *)
    echo "usage: $0 <env> render|services|deploy-extra" >&2
    exit 2
    ;;
esac
