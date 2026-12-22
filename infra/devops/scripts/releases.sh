#!/usr/bin/env bash
# The Helm releases of one environment: the main release (`onboarding`, from VALUES_FILE) and the extra ones named in
# EXTRA_RELEASES in infra/devops/environments/<env>.conf. Used by .github/workflows/{ci,deploy}.yml; works the same from
# a laptop (bash or Git Bash, with helm, yq and jq installed).
#
#   releases.sh <env> render           render every release without a cluster; fails on the first that does not
#   releases.sh <env> services         JSON array of the services every release enables (what images are needed)
#   releases.sh <env> deploy-extra     helm upgrade --install every EXTRA release, all at once (needs REGISTRY, TAG,
#                                      NAMESPACE, a kubeconfig); the main release is deployed by deploy.yml itself
#   releases.sh <env> refresh-synced-secrets
#                                      delete every synced Kubernetes env secret the releases use, so the pods of this deploy
#                                      create them again from Key Vault's current keys AND values (REFRESH_DRY_RUN=true only
#                                      prints). Run BEFORE the helm upgrades. Needs NAMESPACE, a kubeconfig, yq and jq.
#                                      Why: see the mode below
#   releases.sh <env> apply-secret-providers
#                                      kubectl apply the SecretProviderClasses (that already exist in the cluster) of every
#                                      release, rendered at the deploy's tag, BEFORE the helm upgrades. Needs NAMESPACE, REGISTRY,
#                                      TAG, a kubeconfig, helm, yq and jq. Why: see the mode below
#   releases.sh <env> repair-synced-secrets
#                                      a synced env secret that still lacks a key after the releases rolled out (the CSI driver
#                                      re-creates a deleted secret for a pod that is still running, from what that pod mounted):
#                                      delete it and restart the deployment, so the new pods create it from the current
#                                      SecretProviderClass. Nothing when no secret lacks a key. Run before post-check.
#   releases.sh <env> snapshot         write "<release> <revision>" for every release of the environment that is installed to
#                                      $SNAPSHOT_FILE (read-only; run before the deploy, it is what `rollback` goes back to)
#   releases.sh <env> post-check       the deploy works: every deployment rolled out, no pod crash-looping or failing to pull,
#                                      every synced secret has every key, no service-to-service refusal in the logs, and a
#                                      workflow release that loaded nothing is reported. Read-only. Needs NAMESPACE, kubectl, yq, jq
#   releases.sh <env> rollback         helm rollback every release to the revision `snapshot` recorded (needs SNAPSHOT_FILE,
#                                      NAMESPACE). Restores the images and the chart only: database migrations are not undone
#   releases.sh <env> temporal-deploy  install or upgrade the Temporal server (TEMPORAL_* in the .conf; nothing when
#                                      TEMPORAL_VALUES is empty). Needs NAMESPACE and a kubeconfig
#   releases.sh <env> temporal-check   the Temporal pods are ready, the Temporal namespace exists, and the runner
#                                      logged temporal_worker_started. Needs NAMESPACE and a kubeconfig
#
# EXTRA_RELEASES is a space-separated list of <release>=<values file>[,<values file>...]; the files are layered in
# order (later wins), exactly as `helm -f a -f b` does:
#   EXTRA_RELEASES="onboarding-staff=values-customer-okta-dev.yaml,values-staff-dev.yaml,values-customer-parts-off.yaml"
# Paths are relative to infra/devops/values/.
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 <env> render|services|deploy-extra|refresh-synced-secrets|repair-synced-secrets|snapshot|post-check|rollback|temporal-deploy|temporal-check" >&2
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

temporal_release=${TEMPORAL_RELEASE:-temporal}
temporal_repo() {
  helm repo add temporal https://go.temporal.io/helm-charts --force-update >/dev/null
  helm repo update temporal >/dev/null
}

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

# Writes "<secret> <key>" (sorted, unique) for every synced secret the environment's releases declare (the secretObjects of each
# release's SecretProviderClass) to the file $1.
expected_secret_keys() {
  local out=$1 name files
  : >"$out"
  while read -r name files; do
    # shellcheck disable=SC2086
    mapfile -t flags < <(file_flags $files)
    helm template "$name" "$chart" -n "${NAMESPACE:-ns}" "${flags[@]}" \
      --set global.registry=example.azurecr.io --set-string global.imageTag=0000000 </dev/null |
      yq eval-all -N 'select(.kind == "SecretProviderClass") | .spec.secretObjects[] | .secretName as $s | .data[] | $s + " " + .key' - \
        >>"$out"
  done < <(releases)
  sort -u "$out" -o "$out"
}

case "$mode" in
  render)
    status=0
    while read -r name files; do
      # shellcheck disable=SC2086
      mapfile -t flags < <(file_flags $files)
      # RENDER_ALLOW_PLACEHOLDERS=true (the CI render only): an identity not created yet may still be a zero id. The deploy never sets it.
      if out=$(helm template "$name" "$chart" -n "${NAMESPACE:-ns}" "${flags[@]}" \
        --set "global.allowPlaceholders=${RENDER_ALLOW_PLACEHOLDERS:-false}" \
        --set global.registry=example.azurecr.io --set-string global.imageTag=0000000 </dev/null 2>&1 >/dev/null); then
        echo "ok: release $name renders ($files)"
      else
        echo "::error::release $name does not render: ${out//$'\n'/ }"
        status=1
      fi
    done < <(releases)
    # The Temporal server (an external chart): its values must render with the pinned chart, or a chart upgrade that
    # changes the values layout is found here, not in the cluster.
    if [ -n "${TEMPORAL_VALUES:-}" ]; then
      temporal_repo
      if out=$(helm template "$temporal_release" temporal/temporal --version "${TEMPORAL_CHART_VERSION:?}" \
        -n "${NAMESPACE:-ns}" -f "$values_dir/$TEMPORAL_VALUES" </dev/null 2>&1 >/dev/null); then
        echo "ok: temporal server renders (chart $TEMPORAL_CHART_VERSION, $TEMPORAL_VALUES)"
      else
        echo "::error::the Temporal server does not render: ${out//$'\n'/ }"
        status=1
      fi
    fi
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
    # A pod that mounted its Key Vault secrets before the release's SecretProviderClass was updated (Helm applies the
    # Deployment first) lacks the new files: the synced secret is never created and the container stays in
    # CreateContainerConfigError, which nothing retries, so `helm --wait` runs out its 10 minutes. While the upgrades run,
    # recycle such a pod once; the replacement mounts against the current SecretProviderClass.
    recycle_stuck_pods() {
      local seen=" " pod
      while true; do
        sleep 30
        while read -r pod; do
          [ -n "$pod" ] || continue
          case "$seen" in *" $pod "*) continue ;; esac
          seen="$seen$pod "
          echo "::notice::pod $pod has been in CreateContainerConfigError: deleting it so the replacement mounts the current secrets"
          kubectl -n "$NAMESPACE" delete pod "$pod" --wait=false || true
        done < <(kubectl -n "$NAMESPACE" get pods -o json 2>/dev/null | jq -r --argjson now "$(date +%s)" '
          .items[] | select(.metadata.deletionTimestamp == null)
          | select(($now - (.metadata.creationTimestamp | fromdateiso8601)) > 60)
          | select([.status.containerStatuses[]?.state.waiting.reason] | index("CreateContainerConfigError"))
          | .metadata.name' || true)
      done
    }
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
        --set global.registry="$REGISTRY" --set-string global.imageTag="$TAG" \
        --wait --timeout 10m </dev/null >"$logdir/$name.log" 2>&1 &
      pids[$name]=$!
    done < <(releases)
    recycle_stuck_pods &
    recycler=$!
    failed=0
    for name in "${!pids[@]}"; do
      if wait "${pids[$name]}"; then status=ok; else status=FAILED; failed=1; fi
      echo "::group::helm upgrade --install $name ($status)"
      cat "$logdir/$name.log"
      echo "::endgroup::"
      if [ "$status" = FAILED ]; then echo "::error::release $name failed"; fi
    done
    kill "$recycler" 2>/dev/null || true
    exit "$failed"
    ;;

  refresh-synced-secrets)
    # The Secrets Store CSI driver creates a synced Kubernetes secret (the <service>-env secrets, `envFrom` of the pods)
    # when a pod mounts it and never updates one that exists (secret rotation is off), and while the old pod of a rolling
    # update runs it keeps that secret alive. So a release that adds a secret to a service started its new pod without the
    # variable (the workflow runner crash-looped on "USER_SERVICE_TOKEN is required"; the staff API ran without
    # CONFIGURATOR_SERVICE_TOKEN), and a value changed in Key Vault never reached the pods (user-service kept the old
    # USER_SERVICE_TOKENS and answered the runner 401). Every deploy rolls every pod (the image tag changes), so before the
    # releases delete each synced secret the releases use: the new pod's mount creates it again from Key Vault, complete and
    # current. A running pod keeps the environment it already loaded. A secret that does not exist yet (first install) is
    # left alone. The names come from each release's SecretProviderClass (secretObjects), the keys it lacked are logged.
    : "${NAMESPACE:?}"
    expected=$(mktemp)
    trap 'rm -f "$expected"' EXIT
    expected_secret_keys "$expected"
    status=0
    for secret in $(cut -d' ' -f1 "$expected" | sort -u); do
      if ! json=$(kubectl -n "$NAMESPACE" get secret "$secret" -o json 2>/dev/null); then
        echo "ok: secret $secret does not exist yet (the first pod that mounts it creates it)"
        continue
      fi
      have=$(jq -r '(.data // {}) | keys[]' <<<"$json")
      missing=""
      while read -r key; do
        grep -qx -- "$key" <<<"$have" || missing="$missing $key"
      done < <(grep "^$secret " "$expected" | cut -d' ' -f2)
      note=${missing:+ (it lacked:$missing)}
      if [ "${REFRESH_DRY_RUN:-false}" = true ]; then
        echo "::notice::secret $secret would be deleted$note (dry run)"
      else
        echo "::notice::deleting secret $secret$note: the next pod that mounts it creates it from Key Vault's current values"
        kubectl -n "$NAMESPACE" delete secret "$secret" --wait=true || status=1
      fi
    done
    exit $status
    ;;

  apply-secret-providers)
    # Helm applies a custom resource (the SecretProviderClass) after the Deployments, so a pod of this deploy can be created
    # and mount its Key Vault secrets against the OLD secret list: the file of a newly added secret is missing, the synced
    # secret is never created and the container stays in CreateContainerConfigError (dev run 50980777169: the workflow runner
    # after INVITATION_SERVICE_API_KEY was added). So update the SecretProviderClasses first. Only those that exist: on a first
    # install Helm must create (and own) them, and a class made here would make Helm refuse to adopt it. Helm's later upgrade
    # finds the object already as it renders it.
    : "${NAMESPACE:?}" "${REGISTRY:?}" "${TAG:?}"
    status=0
    while read -r name files; do
      # shellcheck disable=SC2086
      mapfile -t flags < <(file_flags $files)
      if ! docs=$(helm template "$name" "$chart" -n "$NAMESPACE" "${flags[@]}" \
        --set global.registry="$REGISTRY" --set-string global.imageTag="$TAG" </dev/null |
        yq -o=json -I=0 'select(.kind == "SecretProviderClass")'); then
        echo "::error::release $name: the SecretProviderClasses could not be rendered"
        status=1
        continue
      fi
      while IFS= read -r doc; do
        [ -n "$doc" ] || continue
        spc=$(jq -r '.metadata.name' <<<"$doc")
        if ! kubectl -n "$NAMESPACE" get secretproviderclass "$spc" >/dev/null 2>&1; then
          echo "ok: SecretProviderClass $spc does not exist yet (the release creates it)"
          continue
        fi
        echo "::notice::updating SecretProviderClass $spc before the release rolls its pods"
        kubectl -n "$NAMESPACE" apply -f - <<<"$doc" || status=1
      done <<<"$docs"
    done < <(releases)
    exit $status
    ;;

  repair-synced-secrets)
    : "${NAMESPACE:?}"
    expected=$(mktemp)
    trap 'rm -f "$expected"' EXIT
    expected_secret_keys "$expected"
    status=0
    for secret in $(cut -d' ' -f1 "$expected" | sort -u); do
      json=$(kubectl -n "$NAMESPACE" get secret "$secret" -o json 2>/dev/null) || continue
      have=$(jq -r '(.data // {}) | keys[]' <<<"$json")
      missing=""
      while read -r key; do
        grep -qx -- "$key" <<<"$have" || missing="$missing $key"
      done < <(grep "^$secret " "$expected" | cut -d' ' -f2)
      [ -n "$missing" ] || continue
      deploy=${secret%-env}
      if ! kubectl -n "$NAMESPACE" get deploy "$deploy" >/dev/null 2>&1; then
        echo "::warning::synced secret $secret lacks:$missing and there is no deployment $deploy to restart"
        status=1
        continue
      fi
      echo "::notice::repairing synced secret $secret (it lacks:$missing): deleting it and restarting deploy/$deploy"
      kubectl -n "$NAMESPACE" delete secret "$secret" --wait=true || status=1
      kubectl -n "$NAMESPACE" rollout restart "deploy/$deploy" || status=1
      kubectl -n "$NAMESPACE" rollout status "deploy/$deploy" --timeout=300s || status=1
    done
    exit $status
    ;;

  snapshot)
    : "${NAMESPACE:?}" "${SNAPSHOT_FILE:?}"
    installed=$(helm -n "$NAMESPACE" list -o json </dev/null)
    : >"$SNAPSHOT_FILE"
    while read -r name _; do
      rev=$(jq -r --arg n "$name" '.[] | select(.name == $n) | .revision' <<<"$installed")
      if [ -n "$rev" ]; then
        echo "$name $rev" >>"$SNAPSHOT_FILE"
        echo "snapshot: $name is at revision $rev"
      else
        echo "snapshot: $name is not installed yet (nothing to go back to)"
      fi
    done < <(releases)
    ;;

  rollback)
    : "${NAMESPACE:?}" "${SNAPSHOT_FILE:?}"
    if [ ! -f "$SNAPSHOT_FILE" ]; then
      echo "::error::no snapshot at $SNAPSHOT_FILE: nothing to roll back to"
      exit 1
    fi
    installed=$(helm -n "$NAMESPACE" list -o json </dev/null)
    status=0
    while read -r name _; do
      before=$(awk -v r="$name" '$1 == r { print $2 }' "$SNAPSHOT_FILE")
      now=$(jq -r --arg n "$name" '.[] | select(.name == $n) | .revision' <<<"$installed")
      if [ -z "$before" ]; then
        echo "::warning::release $name was not installed before this deploy: left as it is"
      elif [ "$now" = "$before" ]; then
        echo "ok: release $name never moved past revision $before"
      else
        echo "::group::helm rollback $name to revision $before (now at ${now:-none})"
        helm rollback "$name" "$before" -n "$NAMESPACE" --wait --timeout 10m </dev/null || {
          echo "::error::could not roll $name back to revision $before"
          status=1
        }
        echo "::endgroup::"
      fi
    done < <(releases)
    exit $status
    ;;

  post-check)
    : "${NAMESPACE:?}"
    fail=0
    bad() { echo "::error::$*"; fail=1; }
    summary=${GITHUB_STEP_SUMMARY:-/dev/null}

    # 1. Every deployment finished its rollout (helm --wait only proves readiness, and a deployment can have been
    #    superseded or left at fewer replicas).
    for d in $(kubectl -n "$NAMESPACE" get deploy -o name); do
      if kubectl -n "$NAMESPACE" rollout status "$d" --timeout=180s >/dev/null 2>&1; then
        echo "ok: $d rolled out"
      else
        bad "$d did not finish its rollout"
      fi
    done

    # 2. No pod stuck in a failing state.
    stuck=$(kubectl -n "$NAMESPACE" get pods -o json | jq -r '
      .items[] | select(.status.phase != "Succeeded") | .metadata.name as $p
      | (.status.containerStatuses // [])[]
      | select((.state.waiting.reason // "") as $r
          | ["CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError", "CreateContainerError"] | index($r))
      | $p + " " + .state.waiting.reason')
    if [ -n "$stuck" ]; then
      while read -r line; do bad "pod ${line% *} is ${line#* }"; done <<<"$stuck"
    else
      echo "ok: no pod is crash-looping or failing to pull"
    fi

    # 3. Every synced secret exists with every key its release declares (key names only: never a value).
    expected=$(mktemp)
    trap 'rm -f "$expected"' EXIT
    expected_secret_keys "$expected"
    for secret in $(cut -d' ' -f1 "$expected" | sort -u); do
      if ! json=$(kubectl -n "$NAMESPACE" get secret "$secret" -o json 2>/dev/null); then
        bad "synced secret $secret does not exist"
        continue
      fi
      have=$(jq -r '(.data // {}) | keys[]' <<<"$json")
      missing=""
      while read -r key; do
        grep -qx -- "$key" <<<"$have" || missing="$missing $key"
      done < <(grep "^$secret " "$expected" | cut -d' ' -f2)
      if [ -n "$missing" ]; then bad "synced secret $secret lacks:$missing"; else echo "ok: synced secret $secret has every key"; fi
    done

    # 4. Service-to-service keys: a caller that user-service or the configurator refuses logs IdentityUnavailable. A line
    #    at start-up (the callee was still starting) is normal, so only one that is still being logged a minute later counts.
    for d in workflow-runner configurator-service bff-internal invitation-service; do
      kubectl -n "$NAMESPACE" get deploy "$d" >/dev/null 2>&1 || continue
      # Capture first: `grep -q` closing the pipe early can fail the pipeline under pipefail.
      recent=$(kubectl -n "$NAMESPACE" logs "deploy/$d" --tail=500 2>/dev/null || true)
      if grep -q 'IdentityUnavailable' <<<"$recent"; then
        sleep 60
        recent=$(kubectl -n "$NAMESPACE" logs "deploy/$d" --since=45s 2>/dev/null || true)
        if grep -q 'IdentityUnavailable' <<<"$recent"; then
          bad "$d still logs IdentityUnavailable: its service token is missing or wrong in <env>-user-service-tokens (or a synced secret is stale)"
        else
          echo "ok: $d logged IdentityUnavailable at start-up only"
        fi
      else
        echo "ok: $d logs no IdentityUnavailable"
      fi
    done

    # 4b. The runner's key at the case-service (and its URL): a wrong or missing key is a 401/403 there, which the runner
    #     logs as service_call_misconfigured (never IdentityUnavailable). Same rule as above: only a line still being
    #     logged a minute later counts.
    if kubectl -n "$NAMESPACE" get deploy workflow-runner >/dev/null 2>&1; then
      recent=$(kubectl -n "$NAMESPACE" logs deploy/workflow-runner --tail=500 2>/dev/null || true)
      if grep -q 'service_call_misconfigured' <<<"$recent"; then
        sleep 60
        recent=$(kubectl -n "$NAMESPACE" logs deploy/workflow-runner --since=45s 2>/dev/null || true)
        if grep -q 'service_call_misconfigured' <<<"$recent"; then
          bad "workflow-runner still logs service_call_misconfigured: its key at the case-service or the user-service is missing or wrong (<env>-case-service-tokens, <env>-user-service-tokens), or CASE_SERVICE_URL points at nothing"
        else
          echo "ok: workflow-runner logged service_call_misconfigured at start-up only"
        fi
      else
        echo "ok: workflow-runner logs no service_call_misconfigured"
      fi
    fi

    # 5. A workflow release that loaded nothing keeps the deploy green: say so (a warning, not a failure: it is a known state).
    if migrate_log=$(kubectl -n "$NAMESPACE" logs job/db-migrate --tail=2000 2>/dev/null); then
      if skipped=$(grep -o 'workflow_release_skipped[^"]*' <<<"$migrate_log" | head -n 3) && [ -n "$skipped" ]; then
        echo "::warning::a workflow release loaded nothing: ${skipped//$'\n'/; } (see infra/devops/docs/workflow-runner-environments.md)"
      else
        echo "ok: no workflow release was skipped"
      fi
    fi

    {
      echo "### post-deploy check ($env): $([ "$fail" = 0 ] && echo passed || echo FAILED)"
    } >>"$summary"
    exit "$fail"
    ;;

  temporal-deploy)
    : "${NAMESPACE:?}"
    if [ -z "${TEMPORAL_VALUES:-}" ]; then
      echo "::notice::No Temporal in $env (TEMPORAL_VALUES is empty)."
      exit 0
    fi
    # The runner (an extra release) needs the server, so this runs before deploy-extra. Needs the Secret
    # temporal-db (the role's password) and the role and databases: infra/devops/jobs/temporal-db-setup.yaml.
    if ! kubectl -n "$NAMESPACE" get secret temporal-db >/dev/null 2>&1; then
      echo "::error::the Secret temporal-db is missing in $NAMESPACE: Temporal's role and databases were not prepared. Set TEMPORAL_DB_ADMIN in $env.conf (the pipeline does it) or do the one-time manual step in infra/devops/jobs/temporal-db-setup.yaml, then run again."
      exit 1
    fi
    temporal_repo
    helm upgrade --install "$temporal_release" temporal/temporal --version "${TEMPORAL_CHART_VERSION:?}" \
      -n "$NAMESPACE" -f "$values_dir/$TEMPORAL_VALUES" --wait --timeout 10m
    # What the Temporal UI shows for a case (list columns and filters). The runner starts a case's workflow with
    # these; one the namespace does not know is only a warning in the runner log (the workflow still starts), so a
    # failure here warns and does not fail the deploy. Keep in step with SEARCH_ATTRIBUTES in
    # services/mckesson-onboard-workflow-runner/src/app/temporal/models.py (a test compares the two).
    search_attributes="CaseId:Keyword CustomerName:Text TenantCode:Keyword OpportunityId:Keyword CustomerType:Keyword WorkflowVersion:Int CaseStatus:Keyword"
    ns_name=${TEMPORAL_NAMESPACE_NAME:-}
    if [ -n "$ns_name" ]; then
      admin=(kubectl -n "$NAMESPACE" exec "deploy/$temporal_release-admintools" -- temporal operator search-attribute)
      addr=(--namespace "$ns_name" --address "$temporal_release-frontend:7233")
      if known=$("${admin[@]}" list "${addr[@]}" 2>&1); then
        for pair in $search_attributes; do
          name=${pair%%:*} type=${pair##*:}
          if grep -Eq "(^|[[:space:]])$name([[:space:]]|\$)" <<<"$known"; then
            echo "ok: search attribute $name exists"
          elif created=$("${admin[@]}" create "${addr[@]}" --name "$name" --type "$type" 2>&1); then
            echo "ok: search attribute $name ($type) created"
          else
            echo "::warning::could not create the Temporal search attribute $name: ${created//$'\n'/ }"
          fi
        done
      else
        echo "::warning::could not list the Temporal search attributes in $ns_name: ${known//$'\n'/ }"
      fi
    fi
    ;;

  temporal-check)
    : "${NAMESPACE:?}"
    [ -n "${TEMPORAL_VALUES:-}" ] || exit 0
    fail=0
    for part in frontend history matching worker; do
      if kubectl -n "$NAMESPACE" rollout status "deploy/$temporal_release-$part" --timeout=300s; then
        echo "ok: $temporal_release-$part is ready"
      else
        echo "::error::$temporal_release-$part is not ready"; fail=1
      fi
    done
    ns_name=${TEMPORAL_NAMESPACE_NAME:-}
    if [ -n "$ns_name" ]; then
      # Capture first: `grep -q` closing the pipe early can fail the pipeline under pipefail.
      if listed=$(kubectl -n "$NAMESPACE" exec "deploy/$temporal_release-admintools" -- \
        temporal operator namespace list --address "$temporal_release-frontend:7233" 2>&1); then
        if grep -Eq "NamespaceInfo.Name +$ns_name[[:space:]]*\$" <<<"$listed"; then
          echo "ok: Temporal namespace $ns_name exists"
        else
          echo "::error::the Temporal namespace $ns_name does not exist"; fail=1
        fi
      else
        echo "::error::could not list the Temporal namespaces (admintools exec failed): ${listed//$'\n'/ }"; fail=1
      fi
    fi
    # The runner takes a moment to connect after its rollout: look for up to a minute. The whole log, not its last lines:
    # the line is written two seconds after start-up, and the runner's request and retry lines (dev: ~1700 lines in four
    # minutes while the configurator restarts) push it out of any fixed tail.
    started=false
    for _ in $(seq 1 12); do
      runner_log=$(kubectl -n "$NAMESPACE" logs deploy/workflow-runner --tail=-1 2>/dev/null || true)
      if grep -q temporal_worker_started <<<"$runner_log"; then
        started=true; break
      fi
      sleep 5
    done
    if $started; then
      echo "ok: the workflow runner logged temporal_worker_started"
    else
      echo "::error::the workflow runner did not log temporal_worker_started"; fail=1
    fi
    exit "$fail"
    ;;

  *)
    echo "usage: $0 <env> render|services|deploy-extra|refresh-synced-secrets|snapshot|post-check|rollback|temporal-deploy|temporal-check" >&2
    exit 2
    ;;
esac
