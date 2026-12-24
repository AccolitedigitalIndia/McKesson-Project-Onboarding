---
name: team_resume-work
description: Pick up a piece of work that was interrupted or stopped, from its WORK_ID (the ticket id, or the short name /team_new-work gave it). Reads the work's progress file, checks what really happened in git and GitHub since, tells the developer where it had reached and what comes next, and continues with the right skill (requirements or build). Use when the user says "team_resume-work MPL-1234", "resume the work", "continue where we stopped", "the session was lost", or pastes a resume command.
when_to_use: Trigger on "/team_resume-work MPL-1234", "/team_resume-work case-view-export", "resume work", "continue my team work after the crash".
argument-hint: "<WORK_ID>  (the ticket id or the short name; without it the unfinished work is listed)"
tags:
  - workflow
  - resume
---

# team_resume-work

Continues work started with `/team_new-work` (or `/team_what-to-build`, `/team_start-build`). It adds no steps of its own to the build: it finds out **where the work really is**, says so, and hands over to the skill that does the next part. The files, the phases and the commit rules are defined once, in `.claude/skills/team_new-work/references/work-files.md`; read it first.

## 1. Find the work

- `$ARGUMENTS` is the WORK_ID. Look for `.claude/work/<WORK_ID>/<WORK_ID>_PROGRESS.local.md` first, then `<WORK_ID>_PROGRESS.md`, in the working tree (the "progress file" below is whichever exists, per `work-files.md`).
- **No argument:** list every `.claude/work/*/*_PROGRESS.md` that is unfinished per `work-files.md`, "What counts as unfinished work" (it decides from the PRs once the directory is on `origin/dev`; read `<WORK_ID>_PROGRESS.local.md` instead of the tracked file when it exists), one line each (id, phase, last updated, who it is waiting on), newest first, and ask which one (buttons for up to three; otherwise ask for the id). None found: say so and offer `/team_new-work`.
- **Not in the working tree:** the files may live on the work's branch (it was pushed, you are on `dev` or another machine). Check `git fetch origin`, then `git ls-remote --heads origin "feat/<WORK_ID>/*"`, and for each hit `git show origin/<branch>:.claude/work/<WORK_ID>/<WORK_ID>_PROGRESS.md`. Also local branches never pushed: `git branch --list "feat/<WORK_ID>/*"` and `git show <local-branch>:.claude/work/<WORK_ID>/<WORK_ID>_PROGRESS.md`; say those files exist only on this machine until the first push. Found: tell the developer the branch and ask before switching to it (`git checkout <branch>`; if the working tree has changes, stop and ask: never stash or discard). Not found anywhere: say so, list what git and GitHub do hold for the id (branches, PRs: `gh pr list --state all --search "<WORK_ID>"`), and ask; **never guess a phase**.
- A progress file that is unreadable or has no `Phase`: show what you can see, say what is missing, and ask the developer where the work was.

## 2. Check what really happened

The file is where the work **was**; the world may have moved. Refresh, read-only:

- `git fetch origin`; the work's branches (`git branch -a --list "*<WORK_ID>*"`), their heads against the sha in the PRs table, and `git worktree list` for unit worktrees.
- Each PR in the table: `gh pr view <n> --json state,isDraft,headRefOid,mergedAt,statusCheckRollup,reviewDecision` (merged? closed? new commits? failing checks? new review comments?), or `mcp__ccd_pr__get_status` when the app has it bound.
- Each unit in the Units table: its `units/<unit>.md` (on its branch or in its worktree) for the last milestone, and whether its branch has commits the table does not know. A unit marked `running` with a branch that has commits and no report was lost mid-way: say so.
- Any `started` row in the agent log with nothing after it: an agent that was lost. List them.

## 3. Say where it is, then continue

In at most 8 lines: the work and its id, the phase and the step, what is done, what changed since the file was last written (a PR merged, a check failed, a unit lost), and the next action with who does it. Then ask once with buttons: **Continue** (recommended), **Show me the progress file first**, **Stop**, **Ask something first**.

On *Continue*, if slice 1's PR has merged and the progress file is still the tracked one, make the `.local.md` copy first (`work-files.md`, "Who creates it"); then write the refreshed facts into the progress file (`Updated`, `Where we are`, one agent-log row `resume: ...`), then hand over by phase:

| Phase in the file | Hand over to |
|---|---|
| `intake`, `requirements` (Route is not `no requirements`) | Load the Skill `team_what-to-build` with `--continue <WORK_ID>`: it reopens the draft plan and its coverage table. |
| `intake` or `clarifying` with Route `no requirements` and no plan | Load `team_start-build` with the saved flags (no `--plan`): it resumes at its intake and clarify steps (1 and 3). |
| `plan-ready` | Ask "Build it now?" (buttons), then load `team_start-build` with `--plan <WORK_ID>` and the saved flags (it starts at step 2). |
| `branch-cut`, `planned`, `building`, `integrating`, `pr-open`, `in-review`, `fixing`, `waiting-on-merge` | Load the Skill `team_start-build` with `--continue <WORK_ID>`. It decides the step from the refreshed facts (a merged prerequisite, a failed check, a lost unit). |
| `done` | **Refresh every PR's state first** (`gh pr view`); if any is open or a draft, treat the phase as `waiting-on-merge`. Only when all are merged or closed: report, say nothing is left, and offer to remove the unit worktrees and branches of the work (only those it created, only after a yes). |
| `stopped` | Ask why it stopped and whether to restart from the plan on a new branch (`team_start-build --plan <WORK_ID> --restart`, after the developer's yes) or leave it. |

The skill you hand over to keeps writing the same progress file. If `/team_new-work` started the run, its intake answers are in the file: do not ask them again.

## Self-learning

A resume is itself a lesson (what interrupted the work, what was lost). Add one line to the `## Lessons` section of the progress file when the cause is known; the skill you hand over to writes the lessons file at the end (`.claude/skills/team_new-work/references/self-learning.md`). When the work is already `done`, write nothing.

## Rules

- **Asking** (`.claude/skills/team_new-work/references/asking-questions.md`, read it before the first question): one question per dialog, always with the option `Ask something first`. When the developer asks something back, in "Other" or in chat, stop, answer it, and leave the question open until they answer it; never go on to the next one.
- **Read first, ask second:** never ask the developer what the progress file or git already says.
- **Never delete, rename or reuse a branch, a worktree or a file of the work** without a yes; never force-push; never merge a PR. The rules of the skills you hand over to apply unchanged.
- **No secrets and no PII/PHI** in anything you write.
- If the plan file and the progress file disagree (for example, a plan edited after approval), say so and ask which holds before going on.
