---
name: sree_upd_docs
description: Bring every page of docs/public up to date with what the current branch changed against dev. Scans the branch's diff, finds the pages that name something the branch removed, changed or added, reads those pages, and amends only what the change makes false or missing. Use when the user says "sree_upd_docs", "update the public docs for this branch", "are the docs in line with my changes", or before opening a PR that changes behaviour, routes, tables, settings or logs.
when_to_use: Trigger on "/sree_upd_docs", "/sree_upd_docs --base origin/dev", "update docs/public for my changes", "scan the public docs against this branch".
argument-hint: "[--base <ref>] [--head <commit>]  (default: origin/dev against the working tree; --head checks a merged PR by its commit, with --base <commit>^)"
allowed-tools: Read, Edit, Write, Grep, Glob, Agent, AskUserQuestion, Bash(python -I .claude/skills/sree_upd_docs/scripts/docs_impact.py:*), Bash(git status:*), Bash(git diff:*), Bash(git log:*), Bash(git branch:*), Bash(git fetch origin dev:*), Bash(git merge-base:*), Bash(git ls-files:*)
---

# sree_upd_docs

Keeps `docs/public/` true to the code of the current branch. It compares the branch with `dev`, finds the pages the change touches, and amends them. It changes documentation only.

## Rules

- **The branch decides.** Only what the diff against `dev` makes false or missing is amended. A page that is out of date for a reason outside this branch is reported, not fixed.
- **Describe how it is, not how it was.** Write the current behaviour. No "before", "now", "previously", "no longer", no ticket or PR numbers, no names of people. (A page that is a design for review, with a status line, may say what is proposed.)
- **Match the page.** Same headings, tables, wording level and HTML as the page already uses. A page is for readers outside the team (clients, product, QA): plain words, the code name in `<code>` only where the page already does that. No new section where a sentence in an existing one will do.
- **Never invent.** A fact goes on a page only if it is in the code of this branch. If the code does not settle it, leave the page as it is and list the question for the user.
- **Never edit these without being asked**: `0.Step_By_Step_Playback_For_All_Teams.html` (the flow versions are released by `/sree_release_wf`), and any page in `docs/TODO/` (not published).
- **No tests.** The PR build runs them. Allowed: reading, the script of step 1, editing files under `docs/public/`.
- **Do not commit or push** unless the user asks. Never work on `dev`: if the current branch is `dev`, stop and say so.

## 1. Find what the branch changed

```bash
git fetch origin dev
python -I .claude/skills/sree_upd_docs/scripts/docs_impact.py [--base origin/dev]
```

To check a PR that is already merged, give its squash commit: `--base <commit>^ --head <commit>`. The pages read are the ones in the working tree.

It compares the working tree with the merge base, so commits and uncommitted edits both count, and it ignores `docs/public`, `.claude`, `docs/TODO`, `knowledge/context` and `.github`. It prints, read-only:

1. pages that still name something the branch **removed** (probably stale);
2. pages that name something the branch **added or changed** (check them);
3. the data model pages that do not name a column or table the branch **added**;
4. things the branch added that **no page names** (does a page need a line?);
5. the changed areas (folders), to pick pages by topic, not only by name.

A column that one migration both adds (the downgrade) and drops (the upgrade) is listed as added; a setting dropped from one file but still read in another is listed as removed. Check both against the code.

The script matches text: it misses a change a page describes in other words, and it flags names that only look alike. Treat it as the list to start from, not as the answer. If it prints "nothing outside docs/public changed", say so and stop.

## 2. Choose the pages

Take every page of lists 1 to 3. Then add pages by topic from list 5, even with no hit:

| The branch changes | Look at |
|---|---|
| a new or removed service, package, app, or a route between them | `1.Overall/*` (the component diagram and its details) |
| the workflow runner, the engine, events, the inbox, the outbox, tasks, timers | `3.Workflow_Engine/*` (read `2.How_A_Case_Runs.html`, `1.WF_Engine_Component_Diagram.html` and `Z_Workflow_Engine_Full_Design_Reference.html` first) |
| a migration, a model, a column, a table | `4.Database_And_Models/*` |
| sign-in, roles, invitations | `2.User_Flows/*` if it has pages, else report that none exists |
| a setting, an environment variable, an operation step | the page that already names its neighbours; if none does, report it |

`README.md` of `docs/public` lists every page with one line: change the line of a page whose subject changed, and add a row for a new page.

## 3. Read, then amend

**Many pages: one read-only subagent per topic group (in one message, in parallel).** When the chosen pages span two or more rows of the table in step 2
(for example `1.Overall`, `3.Workflow_Engine` and `4.Database_And_Models`), or any page is large (the data model and component pages hold JSON or diagram
data on long lines), start one subagent per group. Each one gets: the base ref, the pages of its group, the paths whose diff concerns them, the rules above
(describe how it is, never invent, protected pages), and an instruction to **read and propose only**: it must not edit. It returns, per page, the list from
point 3 below (what is now false or missing, one line each) with the exact old string and the exact new string for each replacement, and the questions
the code does not settle. The main session is the only writer: it checks each proposed replacement against the page and the diff, applies it, and runs
step 4. With one group or a few small pages, do it directly as below.

For each chosen page:

1. Read the page (the diagram and its JavaScript data too: a component diagram keeps its boxes and links in a script block).
2. Read the diff of the files that concern it (`git diff <merge base> -- <path>`), not only the names the script found.
3. List, in one line each, what is now false or missing on the page. Nothing else is touched.
4. Edit with exact replacements. Check each one replaced exactly what you meant (count the matches first).

Special pages:

- **`4.Database_And_Models/1.ER_Diagram.html` and `2.Data_Model.html`** embed the table list as JSON on one long line (`["column", "type", nullable]` per column, `pk`, links). Add or remove the column by an exact string replacement inside that line, copy the type and nullability from the migration, and change both pages the same way. Update the counts the page states ("71 tables") and its row in the README when a table is added or dropped. A new table also needs its place in the links list; if you cannot place it from the migration, report it instead of guessing.
- **`1.Overall/*` component pages** hold boxes and arrows as data. A new call between two components is a new link, not a sentence.
- **`3.Workflow_Engine/2.How_A_Case_Runs.html`** is the page people read first: when the path of an event changes (intake, inbox, wake-up, outbox), change the step that describes it.

## 4. Check

- Run the script again. Names the branch **removed** must be gone from the pages; names it **added** should now be named where a reader would look.
- Every changed page still opens as HTML: tags closed, the JSON on the data model pages is still one line that parses (cut the array out of the line with a small `python -I` script and `json.loads` it).
- `git diff --stat docs/public` shows only the pages you meant.
- A page you meant to leave alone is not in the list.

## 5. Report

One short table: page, what was wrong, what you changed. Then, separately:

- pages the change touches that you did **not** amend, and why (the code does not settle it, the page is a protected one, the topic has no page);
- questions for the user;
- the files changed. Offer to commit them; do not commit.
