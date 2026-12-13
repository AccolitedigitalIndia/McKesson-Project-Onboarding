#!/usr/bin/env bash
# Run one of the one-off Jobs in infra/devops/jobs/ and wait for it: point its image at <registry>:<tag>,
# delete the previous run (a Job's spec is immutable), apply, wait until it completes or fails, print its logs.
# The finished Job is left in place so its logs can be read later; the next run deletes it first.
#
# Used by .github/workflows/deploy.yml. Works the same from a laptop (bash or Git Bash) with a
# kubeconfig for the cluster:
#   infra/devops/scripts/run-job.sh infra/devops/jobs/db-migrate.yaml bounteous-mack-onboard-qa \
#     acrmckessononboardingqa.azurecr.io "$(git rev-parse --short HEAD)"
#
# __ENVIRONMENT__ (db-migrate.yaml) is filled from the ENVIRONMENT variable of this shell (deploy.yml sets it to
# the environment being deployed), or left empty when it is not set: the dev/QA-only migration PWLOGIN_0001 then
# does nothing, which is the safe direction. Export ENVIRONMENT=dev or qa on a laptop to run it there.
#
# Not for link-user.yaml: it also needs a person's email (__EMAIL__), which is never passed through CI.
set -euo pipefail

if [ $# -lt 4 ]; then
  echo "usage: $0 <job file> <namespace> <registry> <tag> [timeout seconds, default 660]" >&2
  exit 2
fi
file=$1 ns=$2 registry=$3 tag=$4 timeout=${5:-660} # the Jobs stop themselves after 600 s (activeDeadlineSeconds)

# The files name the dev registry and the placeholder tag: image: <registry>/<image>:__TAG__
manifest=$(sed -E "s#(image: *)[^/ ]+/([a-z0-9-]+):__TAG__#\1${registry}/\2:${tag}#" "$file")
# Only dev and qa are ever put in the manifest; anything else becomes empty (a value from the shell is not trusted
# into YAML).
case "${ENVIRONMENT:-}" in dev | qa) environment=$ENVIRONMENT ;; *) environment="" ;; esac
if [ -z "$environment" ] && sed '/^[[:space:]]*#/d' <<<"$manifest" | grep -q '__ENVIRONMENT__'; then
  # Not an error (production runs the job without it), but the dev/QA-only revisions then record
  # themselves and create nothing: say so, so a missing ENVIRONMENT in dev or QA is not silent.
  echo "warning: ENVIRONMENT is not dev or qa: the PWLOGIN revisions (password sign-in) will be recorded without creating anything." >&2
fi
manifest=${manifest//__ENVIRONMENT__/$environment}
# __REVISION__ (workflow-release-retry.yaml): a revision id from RETRY_FROM, nothing else is put into the manifest.
if [[ "${RETRY_FROM:-}" =~ ^[A-Za-z0-9_]+$ ]]; then manifest=${manifest//__REVISION__/$RETRY_FROM}; fi
# Comment lines are ignored: the files explain __TAG__ and __EMAIL__ in their headers. Only a placeholder that is
# still in the manifest proper (e.g. link-user.yaml's __EMAIL__) stops the run.
leftover=$(sed '/^[[:space:]]*#/d' <<<"$manifest" | grep -E '__[A-Z]+__' || true)
if [ -n "$leftover" ]; then
  echo "error: $file still has a placeholder after filling in the registry and tag:" >&2
  echo "$leftover" >&2
  exit 2
fi
name=$(kubectl create --dry-run=client -o jsonpath='{.metadata.name}' -f - <<<"$manifest")

# foreground: the previous run's pods are gone before the new Job starts.
kubectl -n "$ns" delete job "$name" --ignore-not-found --cascade=foreground --wait=true
kubectl -n "$ns" apply -f - <<<"$manifest"

deadline=$((SECONDS + timeout))
state=""
while [ $SECONDS -lt $deadline ]; do
  # A failed read (API server hiccup, token refresh) must not end the script under set -e: the Job keeps running,
  # so try again on the next round and still print logs at the end.
  conditions=$(kubectl -n "$ns" get job "$name" -o jsonpath='{range .status.conditions[?(@.status=="True")]}{.type}{" "}{end}') ||
    conditions=""
  case " $conditions " in
    *" Complete "*) state=complete; break ;;
    *" Failed "*) state=failed; break ;;
  esac
  sleep 5
done

# Every pod of the Job, not only one (logs job/<name> picks a single pod, which hides a failed first attempt when
# the Job retries), each line prefixed with its pod.
logs=$(kubectl -n "$ns" logs -l "job-name=$name" --all-containers --prefix --tail=-1) || logs=""
printf '%s\n' "$logs"
# A workflow release that found no approver (no active admin) is skipped, not failed: the deploy stays green, so
# say it where the run page shows it. Retry: infra/devops/jobs/workflow-release-retry.yaml, after the first admin exists.
if grep -q 'workflow_release_skipped' <<<"$logs"; then
  [ -z "${GITHUB_STEP_SUMMARY:-}" ] || echo "### Workflow release skipped: nothing was published (no administrator to approve it). See the job log, then run workflow-release-retry.yaml." >> "$GITHUB_STEP_SUMMARY"
  echo "::warning::a workflow release was skipped (see the workflow_release_skipped line in the job log). Nothing was published. Create the first administrator, then run infra/devops/jobs/workflow-release-retry.yaml"
fi
if [ "$state" = complete ]; then
  echo "job/$name completed"
  exit 0
fi
echo "error: job/$name ${state:-did not finish within ${timeout}s}" >&2
kubectl -n "$ns" describe job "$name" || true
kubectl -n "$ns" get pods -l "job-name=$name" -o wide || true
exit 1
