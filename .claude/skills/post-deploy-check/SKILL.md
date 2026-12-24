---
name: post-deploy-check
description: Check a deployment after the dev (or QA) pipeline ran, from the pipeline result to the pods, the synced secrets, the service-to-service keys and the workflow release. Use after a merge to dev, when a deploy failed or looks half done, or when asked "is dev healthy / did the deploy work / post-deployment check".
tags:
  - deploy
  - ops
  - verification
---

# Post-deployment check

Goal: say whether the deployed environment works, with evidence, and name the one thing that does not. A green pipeline
proves less than it seems: `helm --wait` passes on readiness, and readiness is only a database check.

## Rules (read first)

- **Read-only unless the user approves.** Never change the cluster, Key Vault or a database without a plain yes for that exact action. A question
  to the user ends the message in its own paragraph and names the action and target.
- **Secrets: names and key names only.** Never print or log a value. Compare values inside a script and print booleans (lengths, equal / not equal).
- **Never grant yourself a role** (PIM Owner, AKS roles). Use what the user's `az` login already has. Do not activate PIM unless the user says so.
- **Key Vault firewall**: the vault is closed to unlisted IPs. Add `<your IP>/32` with `az keyvault network-rule add`, work, and remove it with
  `network-rule remove` in a `finally`; confirm it is gone. The IP the vault sees is in the `Forbidden` message ("Client address: ...").
- **Azure CLI from PowerShell**: call `& "C:\Program Files\Microsoft SDKs\Azure\CLI2\python.exe" -IBm azure.cli ...` (`az.cmd` breaks on `&`, `(` and quotes).
- **kubectl needs an interactive device-code sign-in: do not use it directly.** Use `az aks command invoke -g <rg> -n <cluster> --command "bash x.sh" --file x.sh --query logs -o tsv`
  and write the script to the scratchpad. The remote shell is busybox: use `tail -n 20` (not `tail -20`), no `\r`, and `grep -c` on a saved file.
- Report in a short table: what was checked, result, evidence. No "all fine" prose without evidence.

## Run the probes in parallel (subagents)

Sections 2 to 6 do not depend on each other, and each one produces a lot of noisy output (`kubectl`, `az aks command invoke`, log greps). After section 1
(the pipeline) and after the main session has opened the Key Vault firewall for the user's IP (when a probe needs it), start these **read-only** subagents in
**one message** so they run at the same time, with `model: haiku` or `sonnet` (they only collect evidence):

| Subagent | Does | Returns |
|---|---|---|
| pods-and-logs | section 2 | one row: pods, restarts, log hits for `Traceback|IdentityUnavailable|ConfigUnavailable|RuntimeError|ERROR`, with the pod and the line count |
| synced-secrets | section 3 | one row: key names of each `<service>-env` against the `secrets:` lists in `values-*.yaml`; names only |
| service-keys | section 4 | one row: the booleans (lengths, equal / distinct) and the secret names that exist; never a value |
| workflow-release | section 5 | one row: current `onboarding_v2` version, retired ones, the `workflow_release_*` migration line |
| temporal | section 6 | one row: `temporal_worker_started`, cases failing `evaluate_and_apply` |

Brief each one with: the environment, the namespace and cluster names, the rules above (read-only, names only, `az aks command invoke`, busybox shell,
scratchpad for scripts), the exact section to follow, and the shape of the row to return (`check | result | evidence | not checked`). A subagent never
adds or removes a firewall rule, never activates PIM, and never changes the cluster; the **main session** owns the Key Vault firewall (add before the fan-out,
remove in a `finally` after it, confirm it is gone).

The main session reads the rows, does not take a "fine" without its evidence (re-run a probe itself when the evidence is thin), and writes the final table and
the single next action. A subagent's report can be wrong in a confident tone: a failure it reports is checked by the main session before it is named.
If subagents are not available, run sections 2 to 6 one after another as written.

## 1. The pipeline

Since the QA pipeline, `releases.sh <env> post-check` runs sections 2 to 4 (rollouts, crash loops, synced-secret keys, `IdentityUnavailable`) and reports a skipped workflow release (5) inside `deploy.yml`; a red "Post-deploy check" step names what failed. Do the sections below by hand for what it does not cover (the release version in the database, Temporal detail) and for dev runs before this existed.

1. `gh run list --branch dev --limit 3 --json databaseId,headSha,status,conclusion` (the run for the merge commit; the pipeline deploys only from `dev`).
2. `gh run view <id>` for the jobs and the steps of `deploy to <env>`. A failed run: `gh run view <id> --log-failed` and read from the failing step.
3. Steps that must pass, in order: Migrate the database, **Synced secrets with every key**, Helm release, Helm releases (extra), Temporal database/server/check, Smoke test, Rollout check.
4. Note the migration lines: `workflow_release_applied` (or `workflow_release_skipped reason=no_approver|draft_not_ours|...`), then `job/db-migrate completed`.

## 2. Pods and logs

Through `az aks command invoke`: `kubectl -n <namespace> get pods` (no CrashLoopBackOff, restarts 0 or explained, new pods younger than the deploy, one
pod per deployment after the rollout), `get deploy`, and the last log lines of `workflow-runner`, `configurator-service`, `user-service`, `bff-internal`.
Grep for `Traceback|IdentityUnavailable|ConfigUnavailable|RuntimeError|ERROR`.

## 3. Synced secrets (the usual silent failure)

The Secrets Store CSI driver creates `<service>-env` when a pod first mounts it and never updates it afterwards (no rotation), and the old pod of a rolling
update keeps it alive. So a new key or a changed value in Key Vault does not reach a pod by itself. The pipeline step *Synced secrets with every key*
(`releases.sh <env> refresh-synced-secrets`) deletes every synced secret the releases use before the Helm releases, so the new pods recreate them from Key
Vault's current keys and values. Check that the step ran and what it deleted (`::notice::deleting secret ...`). Then check the key names of each
`<service>-env` (`kubectl get secret X -o json | grep -oE '"[A-Z_0-9]+": "'`) against the `secrets:` lists in `values-*.yaml`. If the step is missing
(older pipeline) or a value changed between deploys, delete that service's `<service>-env` secret and restart its deployment (ask first).

## 4. Service-to-service keys

- Runner log `IdentityUnavailable ... HTTP 401` or configurator `identity_unavailable`: the caller (`workflow-runner`, `configurator-service`) is missing from
  `<env>-user-service-tokens`, or user-service has not restarted since it was added (also stale synced secret, see 3). user-service **crash-loops on an unknown
  caller in an old image**, so add entries only after the new image is out.
- Compare token values inside a script (lengths, equal, distinct) and print booleans: configurator tokens `bff-internal` = `<env>-staff-configurator-token`,
  `workflow-runner` = `<env>-workflow-runner-configurator-token`; runner tokens only name known callers.
- Required secret names exist (names only, `az keyvault secret list --query "[].name"`).

## 5. The workflow release

From `infra/devops/docs/workflow-runner-environments.md` ("After the merge: verify"): the current `onboarding_v2` version is the released one
(`config.workflow_current_version`), earlier ones retired, and the configurator/WFC show it. `no_approver` in the migration log means the release loaded nothing
(create an administrator, run the retry Job `infra/devops/jobs/workflow-release-retry.yaml` with `RETRY_FROM`).

## 6. Temporal and the smoke test

`releases.sh <env> temporal-check` looks for `temporal_worker_started` in the runner log. Cases that fail `evaluate_and_apply` with `IdentityUnavailable` mean
section 4, not Temporal.

## Report

One table (pipeline, pods, secrets, keys, release, Temporal), then the single next action and who does it. Keep a list of what you did **not** check.
