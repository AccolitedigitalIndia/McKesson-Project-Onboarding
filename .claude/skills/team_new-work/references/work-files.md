# Work files: how a piece of work is tracked, committed and resumed

Shared by `/team_new-work`, `/team_what-to-build`, `/team_start-build` and `/team_resume-work`. This page is the single definition; the skills point here.

## WORK_ID

One id names the whole piece of work, from the first question to the last PR, and is what the developer types to resume it.

- **The ticket id, upper-case, when there is one** (`MPL-1234`).
- **Otherwise a short, memorable slug** of what is being built: lower-case kebab, at most 30 characters, no date, no number (`case-view-export`, `npi-lookup-retry`). Make it from the developer's own words, and say it back.
- **Valid form:** `^[A-Za-z0-9][A-Za-z0-9-]{0,39}$`; anything else, ask for another.
- **Collisions** (exact id, compared case-insensitively): `.claude/work/<WORK_ID>/` exists, or an **open** PR whose head starts with `feat/<WORK_ID>/` (`gh pr list --state open --json number,headRefName,state` filtered on a `headRefName` starting with `feat/<WORK_ID>/` (the `head:` search qualifier matches a whole branch name, not a prefix)), or a remote branch with that exact prefix that has **no merged PR** (`gh pr list --state merged --head <branch>` is empty for it). A merged PR, and the leftover branch of a merged PR, are history, not a collision. It is the **same work**: offer to resume it (`/team_resume-work <WORK_ID>`), or, for a different piece of work with the same ticket, add a short word (`MPL-1234-docs`). Never overwrite or reuse another work's directory. **A path on `origin/dev` (`git ls-tree -d origin/dev .claude/work/<WORK_ID>`) is not a collision by itself, and neither is a merged PR:** when the only hits are merged work, a follow-up for the same ticket gets the next free id `<WORK_ID>-2`, `-3` (tell the developer; no question needed). Resume applies only to unmerged work.
- The branch is `feat/<WORK_ID>/<short-desc>`; with a slug id `<short-desc>` defaults to `work` when it would only repeat the id. Other slices: `feat/<WORK_ID>/<short-desc>-<slice>`; a restart: `...-r2`.

## Where the files are

One directory per work, nothing else in it, nothing from another work in it:

```
.claude/work/<WORK_ID>/
  <WORK_ID>_WORK_PLAN.md     what to build. Written by /team_what-to-build. The input of /team_start-build.
  <WORK_ID>_PROGRESS.md      where the work has reached. Written by the main session. The input of /team_resume-work.
  units/<unit>.md            where one build unit has reached. Written and committed by that unit.
  agents/<agent>.*.md        briefs and reports of agents that run in VS Code tabs. Git-ignored, never committed.
```

`.claude/` is outside prettier and the generated-context checks, so these files need no formatting pass. The plan's format is `/team_what-to-build`'s `references/build-plan-template.md`.

## The progress file

`<WORK_ID>_PROGRESS.md` is the source of truth for a resume. What you remember of the conversation is not. Format:

```markdown
# <WORK_ID> <short description>
Resume with: /team_resume-work <WORK_ID>
Work ID: <WORK_ID>   Ticket: <MPL-1234 or none>   Sprint: <n or unknown>
Phase: intake | requirements | plan-ready | branch-cut | clarifying | planned | building | integrating | pr-open | in-review | fixing | waiting-on-merge | done | stopped
Created: <date time>   Updated: <date time>
Flags: <--plan-only, --single-pr, --no-review, --confirm-pushes, --local-tests, --tabs, --no-tabs, --quick; or none>
Agents: tabs | background
Route: full requirements | quick requirements | no requirements
Work plan: .claude/work/<WORK_ID>/<WORK_ID>_WORK_PLAN.md (status draft | ready | none yet)
Migrations: <revision ids created, or none>

## Where we are
Last done: <one line>
Next: <one line: the next step and who does it>
Waiting on: <the developer for ..., a merge of PR n, CI, nobody>

## Intake
<the ask and why, in a few lines; where the transcript, the acceptance criteria and other material are (paths or links only, never their content); who asked, who must agree; the choices made>

## PRs
| slice | branch | PR | base | head sha | state | last CI result | review | auto-fix |
|---|---|---|---|---|---|---|---|---|

## Units
| unit | slice | weight | branch | state (not-started, running, done, failed, merged) | last milestone |
|---|---|---|---|---|---|

## Usage
| step | what | subagent tokens | duration | context % | 5h / weekly plan % |
|---|---|---|---|---|---|

## Agent log
| time | agent | event | detail |
|---|---|---|---|

## Lessons
<one line each, appended as they happen: `step | what happened | suggested change`; written to `claude_space` at the end of the run, see `self-learning.md`>
```

`done` only when every PR is merged or closed; while any PR is open or a draft waits, the phase is `waiting-on-merge` (a resume refreshes PR states before trusting `done`). `clarifying` is `/team_start-build`'s own clarify step when the run has no plan; read `Route` as well as `Phase` to decide what to resume (Route `no requirements` with no plan goes to start-build, never to what-to-build). **What counts as unfinished work** (used by `/team_new-work` step 0 and `/team_resume-work` with no argument): a work whose `Phase` is not `done` or `stopped`, **except** that a work whose directory is on `origin/dev` (`git ls-tree -d origin/dev .claude/work/<id>`; slice 1 merged, so that copy is a snapshot whose phase means nothing) is decided **from its PRs**: it is unfinished while any PR of the work is open or a draft (`gh pr list --state open --json number,headRefName,state` filtered on a `headRefName` starting with `feat/<id>/` (the `head:` search qualifier matches a whole branch name, not a prefix), or the PRs table of the progress file), finished when none is. This keeps a multi-PR work in the list after PR 1 merged. **Which progress file:** `<WORK_ID>_PROGRESS.local.md` when it exists, else the tracked `<WORK_ID>_PROGRESS.md`; every read and write of a skill goes to that one file (below). `state` of a PR: `not-opened`, `open`, `draft-waiting-on:<slice>`, `merged`, `closed`. The plan has the brief; the progress file does not repeat it.

### The agent log: every agent records where it reached

One row per event, **short, no PII/PHI, no secrets, no pasted content**. Events: `started`, `milestone`, `done`, `failed`, `blocked`.

- **The main session writes the progress file, and is its only writer.** Before it starts any subagent it writes `started` (role, what it was asked); when the report arrives it writes `done` / `failed` / `blocked` with the result in one line, and the `subagent_tokens` in Usage. A subagent that never reports therefore shows as `started` with nothing after it: that is how a resume knows it was lost.
- **Read-only subagents** (scouts, the analyst, the planner, the challenger, the reviewers) cannot write files (in a VS Code tab an agent writes only its own `agents/<agent>.report.md`): the main session records their events.
- **Build units write their own file**, `units/<unit>.md`, in their worktree, so parallel units never touch the same file (the format is also written into each unit brief, because the skill files may not exist in a worktree). A unit's file holds: its goal in one line, then one line per milestone (`reset to <sha> done`, `installs done`, `<files> written`, `checks run: <result>`, `committed <sha>`, `blocked: <why>`), each with a time. The unit updates it at every milestone, **commits it together with its code** (and in a commit of its own when it stops or fails, so a half-finished unit leaves a trail), and never pushes. The main session reads it when it merges the unit and copies the last milestone into the Units table.
- **Privacy scan before every `git add`:** grep the work directory for email addresses, phone numbers, 10-digit numbers (NPI) and the DEA pattern `[A-Z]{2}[0-9]{7}`; any hit stops the commit until it is removed. Pasted transcripts are saved to the scratchpad (outside the repo) and only their path is recorded; the work directory holds only the kinds of file above. Roles, not names.
- **Each phase change and each step boundary** also updates `Phase`, `Where we are` and `Updated`.

## Who commits what, and where

Only the files in `.claude/work/<WORK_ID>/` are ever committed by this protocol, with `git add .claude/work/<WORK_ID>` (never `git add -A` or `.`), and never on `dev`.

1. **`/team_new-work` and `/team_what-to-build` do not commit.** No branch exists yet. The directory stays as new, untracked files; they carry over to the branch that `/team_start-build` cuts.
2. **`/team_start-build`, right after it cuts the first branch,** makes the first commit on it: `work(<WORK_ID>): add work plan and progress`.
3. **While it runs and slice 1 is unmerged,** the progress file (and the merged `units/` files) are committed on **slice 1's branch**, one commit `work(<WORK_ID>): progress` riding with a code push of that branch (never a push of its own); it records the *previous* push's sha. Other slices' branches carry no work files. The main checkout **stays on slice 1's branch for the whole run**; any other slice is integrated in a worktree (`git worktree add .claude/worktrees/<slice> <branch>`).
4. **After slice 1 has merged,** no more progress commits go on PR branches (they would conflict with `dev`'s copy and force a force-push), and **the tracked copy is never edited again** (an edited tracked file would block `/reset-branch` and pulls). From then on the progress is written to `<WORK_ID>_PROGRESS.local.md` beside it, which is git-ignored (`.gitignore`: `.claude/work/*/*_PROGRESS.local.md`). **Who creates it:** whoever first notices that slice 1's PR is merged (the end-of-run report, `/team_resume-work`, or `/team_start-build --continue`) copies the tracked file to `.local.md` **before writing anything**, and uses it from then on; if the tracked file already has local edits at that moment, copy it as is and `git checkout -- <tracked file>` to restore it (it is only a snapshot). It is resume-only; the committed copy is a snapshot and `gh pr view` wins over both. A resume reads PR state from GitHub. When the work is finished, say the local file can be deleted.
5. **Units** (the one exception to "only the main session writes", by design) commit their own `units/<unit>.md` on their unit branch as above; merging the unit into its slice's branch brings the file in, without conflicts.
6. The final report says where the committed files are (branch and PR), because they will be in that PR's diff. Reviewers should expect `.claude/work/<WORK_ID>/` in it.

The files are plain notes: no secrets, no tokens, no PII/PHI, no customer data, no pasted transcript. A transcript is referenced by location only.
