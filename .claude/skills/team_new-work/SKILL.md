---
name: team_new-work
description: One command from an idea to reviewed pull requests. Takes no arguments: it asks the developer everything (what to build and why, ticket, sprint, any discussion transcript, any acceptance criteria, how clear the task is, how careful to be), gives the work a memorable WORK_ID (the ticket id when there is one), then runs /team_what-to-build to agree the requirements into a work plan, and /team_start-build to build that plan with parallel agents and open the PRs. Tracks progress in files so an interrupted run is resumed with /team_resume-work <WORK_ID>. Use when the user says "team_new-work", "new work", "start new work", "I have a new ticket", or does not know which team skill to use.
when_to_use: Trigger on "/team_new-work", "start new work", "new ticket, take it from idea to PR", "I have a task, help me build it".
argument-hint: "(no arguments: everything is asked)"
tags:
  - workflow
  - requirements
  - multi-agent
---

# team_new-work

The front door for the team skills. The developer types `/team_new-work` and nothing else: you ask, then you run **`team_what-to-build`** (requirements into a work plan) and **`team_start-build`** (the plan into reviewed PRs) in turn, handing each the answers already given so nothing is asked twice. Everything is tracked in the work's own files under `.claude/work/<WORK_ID>/`, so a lost session is picked up again with **`/team_resume-work <WORK_ID>`**.

Read `references/work-files.md` first: it defines the WORK_ID, the three files, what every agent records, and who commits what. This skill adds no rules of its own to the two it runs: when a step says "run it", load it with the Skill tool and follow it, with the changes under "Running them from here".

If `$ARGUMENTS` is not empty, say once that this skill asks everything itself, and use a ticket id found there only as the pre-filled answer to the ticket question.

## 0. Is there unfinished work?

Before asking anything new, look (no questions yet) for `.claude/work/*/*_PROGRESS.md` that is unfinished per `work-files.md`, "What counts as unfinished work" (it decides from the PRs once the directory is on `origin/dev`; read `<WORK_ID>_PROGRESS.local.md` instead of the tracked file when it exists). None: go to step 1. Any: list each in one line (id, phase, last updated, waiting on) and ask with buttons: **Resume `<id>`** (one button per item, at most two, newest first; any others are listed and resumed by typing the id), **Start something new**, **Ask something first**. *Resume* means: hand over to the Skill `team_resume-work` with that id, and stop. Never delete or overwrite an earlier work's files.

## 1. Ask everything once

**Self-learning** (`references/self-learning.md`): read the newest lessons from `claude_space` once, as advisory hints (silently skipped when there are none), keep the `## Lessons` section of the progress file as the run goes, and offer to write one lessons file at the end. Say so in the two-line summary below (*"at the end I'll ask whether to save this run's lessons to the `claude_space` branch"*).

Create the app's task list when available (`mcp__ccd_turn__update_plan`): Questions, Requirements, Plan approved, Build, PRs and review, Report. Tell the developer in two lines what will happen and when you are needed: *"I'll ask a few questions, then agree what to build with you, then agents build it and open the PRs. I need you for the answers, one yes on the plan, a yes or no on Auto-fix and, if you chose it, a yes before each push; after the plan is approved you can step away."* (In VS Code the build's agents open in tabs that need an Enter: `team_start-build` says so when it starts, so leave out "you can step away" there.)

Ask in **one message**, in plain words, and say that every item except the first is optional:

1. **What do you want to build or change, and why?** (free text; a pasted ticket is fine)
2. **Ticket number?** (`MPL-1234`; none is fine)
3. **Sprint number?**
4. **Who asked for it, and who must agree it is right?**
5. **Is there a transcript of a discussion about it?** If yes: the file name or location (or paste it), and which part matters if it is long.
6. **Are there acceptance criteria already?** Where (or paste them), and whether they are agreed or a first draft.
7. **Anything else I should read or know?** Design pages, mock-ups, related tickets or PRs, emails, a deadline, something already decided or ruled out.

**Asking** (`.claude/skills/team_new-work/references/asking-questions.md`, read it before the first question): one question per dialog, always with the option `Ask something first`. When the developer asks something back, in "Other" or in chat, stop, answer it, and leave the question open until they answer it; never go on to the next one.

If the reply to that message contains a question, answer it before going on. Then ask these four with `AskUserQuestion`, **one dialog each** (recommended answer first, `Ask something first` last):

- **How clear is the task?** *Rough or vague: work out the requirements with me* (recommended; full `team_what-to-build`), *Mostly clear: confirm the requirements quickly* (`--quick`), *Completely clear and small: skip requirements* (straight to the build; `team_start-build` still asks what it needs).
- **How careful should the build be?** (several can be chosen) *Normal: neither of these*, *Ask me before every push* (`--confirm-pushes`; recommended for a first run), *Also run the unit tests locally* (`--local-tests`; default is that the PR build runs the tests).
- **Pull requests:** *Split into small PRs when it makes sense* (recommended), *One PR* (`--single-pr`).
- **Review:** *Run the code review on each PR* (recommended), *Skip it* (`--no-review`; for docs-only or tiny changes).

## 2. Give the work its WORK_ID, create its files, say how to resume

1. **Decide the WORK_ID** (`references/work-files.md`): the ticket id if there is one, otherwise a short memorable name made from what the developer wants to build. If `.claude/work/<WORK_ID>/` or a branch `feat/<WORK_ID>/*` already exists, it is the same work: offer `team_resume-work <WORK_ID>` or a different id.
2. **Create `.claude/work/<WORK_ID>/<WORK_ID>_PROGRESS.md`** from the format in `references/work-files.md`: `Phase: intake`, the route and flags from the four choices, and the Intake section (the ask and why, the locations of the transcript, criteria and other material, who asked and who must agree). Locations only; never paste the transcript or any personal data into it. No commit: no branch exists yet.
3. **Tell the developer, in a block they can copy**, right now and again whenever the run stops or ends:

   > Your work ID is **`<WORK_ID>`**. If this is interrupted or stops in between (a closed session, an error, you step away), pick it up again with:
   > `/team_resume-work <WORK_ID>`

## 3. Requirements: `team_what-to-build`

(Skipped when the developer chose to skip requirements: set `Route: no requirements` and go to step 5 with no plan.) Update the progress file (`Phase: requirements`, an agent-log row). Load the Skill `team_what-to-build` with `--quick` when chosen, and follow it **with the intake already answered**: pass it items 1 to 7 as the developer wrote them and the WORK_ID, so its step 1 asks nothing (an item that is empty stays empty). It runs its discovery, reflect-back, question rounds, challenge and plan, writes `<WORK_ID>_WORK_PLAN.md` in the work's directory, and ends with the developer's yes to "Is this exactly what to build?".

When the plan is `Status: ready`, **do not stop at its hand-off**: you are the hand-off. Set `Phase: plan-ready` in the progress file.

If the developer stops (says "not yet", or leaves), the plan stays `draft`; write the lessons file (`references/self-learning.md`, section 2), print the resume block of step 2.3 and end.

## 4. Gate: build it now?

One question with buttons: **Build it now** (recommended), **Stop here, keep the plan**, **Ask something first**. Show, in three lines, what the build will do (the plan's goal, how many PRs and units are likely from its split hints, and that the developer is needed only for the plan yes, an Auto-fix answer and, with `--confirm-pushes`, each push; in VS Code also to press Enter and answer the permission prompts in each agent's tab). *Stop here* ends the run: write the lessons file (`references/self-learning.md`, section 2) and print the resume block of step 2.3.

## 5. Build: `team_start-build`

Load the Skill `team_start-build` with `--plan <WORK_ID>` and the flags chosen in step 1 (`--confirm-pushes`, `--local-tests`, `--single-pr`, `--no-review`), **with the intake already answered**: its step 1 asks nothing (the plan carries the ticket, sprint and short description). If requirements were skipped there is no plan: run it without `--plan`, giving it items 1 to 7 and the WORK_ID as its intake answers, so its own analyst and clarify steps do the requirements work (it writes the plan file itself from the brief it agrees).

It cuts the branch and makes the first commit of the work's files, runs the plan approval (the developer sees the split into units and PRs and approves it), the build in worktrees (each unit recording its progress), the checks, the PRs, the CI monitor and the review, and ends with its report.

## 6. Report

Write the run's lessons file to `claude_space` (`references/self-learning.md`, section 2) and print its link as the last line. Print the `team_start-build` report as it ends (next steps first, then the tables). Add: the WORK_ID and the resume block of step 2.3, where the committed work files are (the branch and the PR whose diff contains `.claude/work/<WORK_ID>/`), and anything still open (a dependent PR waiting for a merge, a failing check, an unanswered question).

## Running them from here: what changes in the two skills

- **Intake is not repeated.** Each skill's intake step uses the answers you pass and asks only what is still missing (for example a sprint number, when its migration section needs it).
- **Nothing is skipped silently:** the "Is this exactly what to build?" of `team_what-to-build` and the split approval of `team_start-build` (step 4: units and PRs) still need the developer's yes. `team_start-build` skips only its own "Build exactly this plan?" question, because the sign-off just happened.
- **The hand-off between them is yours.** `team_what-to-build` does not end the run; you carry its plan to `team_start-build`.
- **One progress file for the whole run** (`<WORK_ID>_PROGRESS.md`): all three skills write into it, and so does every agent they start, by the rule in `references/work-files.md`. This skill keeps no other state. A lost session is recovered with `/team_resume-work <WORK_ID>` (or by running `/team_new-work` again and choosing Resume).
- **Privacy, read-only discovery, the migration naming, the no-merge and no-force-push rules** are those of the two skills, unchanged.
