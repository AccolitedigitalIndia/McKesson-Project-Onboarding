---
name: new-work
description: Start a task the clean way - cut a new branch from the latest dev, do the work described, then commit, push and open a PR from the new branch into dev. Use when the user types "/new-work -d <description>" or says "new work", "start a new task on a new branch and raise a PR".
tags:
  - git
---

# New work: branch from dev, then a PR into dev

Usage: `/new-work -d <description> [--ticket MPL-123 | --no-ticket] [--draft]`

`-d` is the description of the work. It names the branch and becomes the PR title and summary. Without `-d`, ask for it once.

## Steps

1. **Branch.** Follow `new-branch-from-dev`: `git status --porcelain` (uncommitted changes are carried over, never discarded), `git checkout dev`, `git pull --ff-only origin dev` (stop if it is not a fast-forward),
   then `git checkout -b <type>/<slug>`. Type is one of `feat`, `fix`, `chore`, `ci`, `docs`, `deploy`; the slug is 2-5 lower-case words from the description. Check `git ls-remote --heads origin <name>` first: never reuse an existing name.
   Say in one sentence which branch you cut and from which commit. Never create a second branch for the same task.
2. **Do the work** the description asks for, on that branch only. If the description names no change to make (the user will make the changes), stop after step 1 and say that the PR is opened on the first commit: GitHub refuses a PR with no difference from `dev`.
3. **Check without running tests locally** (project rule): only the static checks that fit the files (ruff, mypy, tsc, eslint, prettier) and, for Python or TypeScript edits, the `add-logging` checklist. The PR build runs the tests.
4. **PR.** Use the `create-pr` skill with `--base dev` and the head set to this branch: it commits the files by explicit path, pushes (plain push, never force) and opens the PR. Pass the ticket flag through; with neither flag, ask once. The title is `<scope>: <imperative summary>` from `-d`.
5. **Watch the build** of the PR (`gh pr checks <n>`, in the background) and fix a red job with a new commit on the same branch. Say the PR URL, the branch, and the result of the build.

## Rules

- Never commit on `dev`, never force-push, never amend, never merge the PR; merging is the user's.
- One branch and one PR per task; later changes of the same task go on the same branch.
- Never touch the user's other uncommitted files without telling them; list what goes into the commit.
- Ask before using a worktree or another folder.
