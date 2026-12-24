# Progress, usage and resuming a build

The work's files, the WORK_ID, the progress-file format, what every agent records and who commits what are defined in **`.claude/skills/team_new-work/references/work-files.md`**. Read it before the first write. This page adds only what is specific to the build: writing times, usage rows, and resuming.

The progress file is `.claude/work/<WORK_ID>/<WORK_ID>_PROGRESS.md`; the plan is `<WORK_ID>_WORK_PLAN.md` beside it; each build unit writes `units/<unit>.md`. A run can outlive the session (a long conversation is summarized, a dependent PR waits days for a merge), so the progress file is the source of truth, not what you remember.

## When the main session writes it

Update the progress file (`Phase`, `Where we are`, `Updated`, and the agent log) at the **start and the end of every step**, and in particular:

- **before** starting any subagent (`started`, its role) and **when its report arrives** (`done` / `failed` / `blocked`, one line of result, tokens in Usage);
- after the branch is cut (`Phase: branch-cut`), after the plan is approved (`planned`), when units start (`building`), after each unit is integrated (`integrating`, and the Units table), after each push and PR opened (`pr-open`, the PRs table), after each CI result or review (`in-review`), in each fix round (`fixing`, with the round count), when a PR merges, and at the end (`done`, or `stopped` with the reason);
- the progress file is committed with a code push of slice 1's branch while slice 1 is unmerged (`work-files.md`, "Who commits what, and where"); afterwards it is a local, resume-only file; between pushes it is a plain working-tree change.

## Recording usage (to find where the tokens go)

Nothing here estimates; it copies numbers the tools give you. Add a row to the Usage table:

- **For every subagent that ends** (analyst, planner, each unit, each log reader, each fix-diff reviewer): the `subagent_tokens` and `duration_ms` of its completion notice, with its role in "what".
- **At each step boundary** (end of steps 2, 4, 5, 6, 7, and each fix round): `mcp__ccd_session_mgmt__get_usage` (self): the context window's percent used, and the 5-hour and weekly plan percent. A boundary row has no subagent figure.
- Commit reviews (python/react reviewers) are ordinary subagent rows. An optional whole-PR `/sree_reviews` runs inside the skill: record the rounds you can see, and the context and plan percent before and after.

The report (step 9) shows one line: subagent tokens by role (analyst, planner, units, review, other), the final context percent, and the plan percent used by the run (last row minus first). Two or three runs of this give the data to tune the skill; compare the same ticket done in one session when you can.

## Resuming: `/team_start-build --continue <WORK_ID>`

(`/team_resume-work <WORK_ID>` does the lookup and the "where are we" summary first, then calls this.)

1. Read the progress file (`<WORK_ID>_PROGRESS.local.md` when it exists, else the tracked one). If slice 1's PR has merged and you are on the tracked one, make the `.local.md` copy first (`work-files.md`, "Who creates it") and write only to that from now on. If it does not exist, say so and stop (do not guess a run from branch names).
2. Refresh the facts, never trust the file's old state: `git fetch origin`; `gh pr view <n> --json state,isDraft,headRefOid,mergedAt,statusCheckRollup,reviewDecision` for every PR in the table; `git branch --list` and `git worktree list` for the branches and worktrees; each unit's `units/<unit>.md` for its last milestone; and the agent log for a `started` with no result (a lost agent; with `Agents: tabs`, read its `agents/<agent>.report.md` and ask whether its tab is still open before calling it lost).
3. Read `agent-tabs.md`, decide `Agents:` again ("When") and record it; for an agent whose tab is still open, start its `wait` again. Keep the file's `Flags:` (a `--plan-only` run that is continued is no longer plan-only; drop that flag). Decide from the refreshed state:
   - `Phase: planned` (a `--plan-only` run): the plan is approved; start at step 5 (re-check that the branch exists and `dev` has not moved in the paths the units own).
   - `Phase: branch-cut`, `building` or `integrating`: read the Units table, each `units/<unit>.md` and the branches; continue with the units not yet merged (step 5), re-running the single-head check of step 6.1 before any push.
   - `Phase: clarifying`: the run had no plan; resume at step 3.
   - `Phase: waiting-on-merge` or any PR `open`: refresh states and do what the lines below say.
   - A **unit was lost** (`running` in the table, a `started` with no result): follow "When a unit does not come back `done`" in `references/build-units.md`: read its worktree and branch, then treat it as `done` with unverified checks or start it again once.
   - A **prerequisite merged** and a dependent slice is `draft-waiting-on:<slice>`: do the rebase of `references/slicing-and-prs.md` ("After the prerequisite merges"), ask for the one force-push, mark ready, then step 7 for that PR.
   - A PR is `open` with a failed check or open review findings: go to the fix loop (step 8) with the count of rounds already used.
   - `Phase: stopped` with `--restart`: new branch `-r2`, same plan (SKILL.md, Flags).
   - Everything merged or closed: report, set `Phase: done`, and offer to remove the branches and worktrees of the run.
   - The local branch is missing or behind the remote: say so and ask; never reset a branch to fix it.
4. Say in two lines what the state is and what you will do next, write an agent-log row `resume: <what>`, then do it.

## A new run for a work that already has files, a branch or a PR

At the end of step 1 (see SKILL.md) a hit means: tell the developer what exists and offer `/team_resume-work <WORK_ID>`, a different id, or stopping. Never reuse, delete or rename an existing branch of the work.
