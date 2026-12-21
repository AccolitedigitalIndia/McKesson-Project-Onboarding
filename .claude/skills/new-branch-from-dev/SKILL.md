---
name: new-branch-from-dev
description: Cut a new branch from the latest dev for the work of this session, so nothing is committed on dev. Use when the user says "create a new branch from dev", "new branch for these changes", or before starting a task while on dev.
tags:
  - git
---

# New branch from dev

One branch per task, always cut from an up-to-date `dev`. `dev` is never committed to directly.

## Steps

1. `git status --porcelain`. Uncommitted or untracked changes are carried to the new branch (never discarded, never stashed unless `checkout` refuses).
2. `git checkout dev`, then `git pull --ff-only origin dev`. If it is not a fast-forward, stop and say so (no merge, rebase or reset).
3. Name the branch after the task: `<type>/<short-slug>` with a type from `feat`, `fix`, `chore`, `ci`, `docs`, `deploy` (for example `ci/qa-release-branch`).
   The user's name wins if they gave one. Check `git ls-remote --heads origin <name>` first: a remote branch `a/b` blocks a branch `a`
   (Git cannot hold both), and an existing branch of the same name must not be reused.
4. `git checkout -b <name>`. Say in one sentence which branch you cut and from which commit (`git rev-parse --short dev`).
5. Keep **one** branch for the whole task: later changes of the same task go on it, not on a new branch. Ask before using a worktree or another folder.

## Rules

- Never delete or rename someone else's branch (the repo has about 40 teammate and `PROTECTED_*` branches).
- No force-push, no amend, no commit on `dev`. Commit and push only when the user asks; a PR is opened with the `create-pr` skill.
