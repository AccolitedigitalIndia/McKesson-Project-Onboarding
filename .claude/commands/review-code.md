---
description: Review current changes with the react-reviewer, python-reviewer and generic-code-reviewer agents
argument-hint: "[--full] [--react-only] [--python-only] [--generic-only]"
---

Review code in this repo using the project's review agents. Arguments: $ARGUMENTS

## Agents

| Agent                   | Scope                                                                                                    |
| ----------------------- | -------------------------------------------------------------------------------------------------------- |
| `react-reviewer`        | `apps/web-*`, `packages/js`, `scripts/codegen` (`.ts`, `.tsx`, `.css`)                                   |
| `python-reviewer`       | `apps/bff-*`, `packages/python`, `services`, `scripts` (`.py`, Alembic migrations)                       |
| `generic-code-reviewer` | Everything changed, language-agnostic: correctness, clarity, security, design (and `infra/`, config, docs) |

## Steps

1. Run `git status --porcelain` and `git diff HEAD --name-only` to find changed files. If `--full` is given, review the whole codebase instead of the diff. If there are no changes and no `--full`, say so and stop.
2. Pick agents:
   - `--react-only`, `--python-only` or `--generic-only` runs just that agent.
   - Otherwise run `generic-code-reviewer` always, `react-reviewer` only if frontend files changed (or `--full`), and `python-reviewer` only if Python files changed (or `--full`).
3. Launch the chosen agents **in parallel in a single message** with the Agent tool. In each prompt, list the changed files in that agent's scope (or state "full codebase review" for `--full`) and tell it to follow its own instructions and output format, and to check **tenant isolation** (ADR-0008) on every change: any code that lets a user reach another tenant's data is a Blocker.
4. When all agents finish, merge their reports into one summary:
   - Findings grouped Blockers → Should fix → Nits, each tagged with the agent that raised it and `file:line`.
   - Duplicate findings merged.
   - The automated check results (lint, typecheck, tests) from each agent.
   - An overall verdict (approve / approve with changes / request changes).
5. Do not edit any files. Offer to fix findings only after presenting the report.
