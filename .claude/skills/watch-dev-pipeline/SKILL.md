---
name: watch-dev-pipeline
description: Watch the dev-pipeline run that a merge to dev starts, report each stage as it finishes, and on a failure read the failing step and say the cause. Use when the user says they are merging to dev, "watch the pipeline", "is the deploy done", or after a push to dev.
tags:
  - deploy
  - ci
  - monitoring
---

# Watch the dev pipeline

The pipeline (`dev-pipeline`: ci, build per image, deploy to dev) runs on every push to `dev`. Do not wait for the user to paste results: watch it with `gh`.

## Steps

1. **Find the run** for the merge commit: `git fetch origin dev`, then `gh run list --branch dev --limit 3 --json databaseId,headSha,status,conclusion`.
   If the PR is not merged yet, poll `gh pr view <n> --json state` (15 s, in the background) until `MERGED`, then take the run whose `headSha` is the merge commit.
2. **Watch in the background**: `gh run watch <id> --interval 30 --exit-status` with `run_in_background`, never a foreground sleep loop. Tell the user in one sentence that it is watched.
3. **Per stage**, from `gh run view <id>`: ci jobs (a red job: name it), builds, then `deploy / deploy to dev` and its steps in order: Migrate the database, Synced secrets
   with every key, Helm release, Helm releases (extra), Temporal database / server / check, Smoke test, Rollout check. Report the step that failed, not the whole log.
4. **A failure**: `gh run view <id> --log-failed`, strip the prefix (`sed -E 's/^[^\t]*\t[^\t]*\t[^ ]* //'`), read from the failing step, and look for the first real error
   (`##[error]`, `Error:`, `UPGRADE FAILED`, `Traceback`, `not ready`). The "Cluster state (on failure)" block at the end has `helm list`, pods and events: use it.
   A job that fails in a test it never touched is likely a flake: re-run only the failed jobs (`gh run rerun <id> --failed`) once and say so.
5. **A green run** still needs the post-deployment check (skill `post-deploy-check`): pods, synced secrets, service keys, the workflow release.
6. **Say the result in one or two sentences**: run id, head commit, green or the failing step with its cause, and the next action and who does it.

## Rules

- Read-only: never re-run a deploy, delete a secret or change the cluster without the user's yes for that action.
- Do not use `kubectl` directly (device-code sign-in): see `post-deploy-check` (`az aks command invoke`).
- Short messages; the user asked for single-sentence answers.
