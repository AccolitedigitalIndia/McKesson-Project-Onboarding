---
name: reset-branch
description: Move the repo back to dev, pull it, and delete every other local branch. Use when the user says "reset branch", "move to dev, pull, delete all other local branches", or after a PR was merged and the local branches are no longer needed.
tags:
  - git
  - cleanup
---

# Reset branch: go to dev, pull, delete the other local branches

Local branches only. Never touch remote branches, other people's work or worktrees.

## Steps

1. `git status --porcelain`. Uncommitted changes: say which files, and carry them to `dev` (`git checkout dev` keeps them) or stash them only if
   `checkout` refuses; never discard them.
2. `git checkout dev` then `git pull --ff-only origin dev`. If the pull is not a fast-forward, stop and say so (never merge, rebase or reset).
3. `git branch -vv`: list every local branch except `dev` (also never delete `main`, `master` or the current branch).
4. For each branch decide how to delete it:
   - Pushed and merged or squash-merged (its tip equals `origin/<branch>`, or its PR is MERGED/CLOSED per `gh pr list --head <branch> --state all`):
     `git branch -D <branch>` (`-d` refuses a squash-merged branch).
   - Commits that exist nowhere else (no upstream, or ahead of it): do **not** delete. List them with `git log --oneline origin/dev..<branch>` and ask once.
5. `git worktree list`: report extra worktrees; do not remove them unless asked.
6. Finish with `git branch` and `git status --porcelain`, and say in one sentence what was deleted and what was kept and why.

## Rules

- `dev` is never committed to directly: if work must continue, cut a new branch from it (ask first, and keep one branch per task).
- No `--force` on any push, no remote deletes, no `git reset --hard`.
