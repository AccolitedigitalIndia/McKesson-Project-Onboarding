---
name: sree_release_wf
description: Release a flow version of the onboarding workflow (the version is an argument, for example v2.3) to the database. Reads that version's tab in the playback page and fails if the page has none, finds what the draft workflow SQL lacks, edits the draft SQL and reference data, freezes it as the next Alembic release, checks it without running tests, then resets the local database and starts the Workflow Test Console. Use when the user says "sree_release_wf v2.3", "release workflow v2.4", "release the new version of the workflow".
when_to_use: Trigger on "/sree_release_wf v2.3", "/sree_release_wf v2.4 --replaces 5", "release the v2.4 workflow".
argument-hint: "<flow version, e.g. v2.3> [--replaces <database version>|none] [--note \"...\"]  (the flow version is required; --replaces is asked when not given)"
allowed-tools: Skill, Read, Write, Edit, Grep, Glob, AskUserQuestion, Bash(python -I .claude/skills/sree_release_wf/scripts/extract_flow_tab.py:*), Bash(git status:*), Bash(git diff:*), Bash(git log:*), Bash(git branch:*), Bash(git ls-files:*), Bash(poetry run python -m mckesson_db.workflow_release:*), Bash(python -I:*)
---

# sree_release_wf

Argument: the **flow version** (`v2.3`, `v2.4`, ...), required. Without it, stop and ask for it. Turns that flow version's tab of `docs/public/3.Workflow_Engine/0.Step_By_Step_Playback_For_All_Teams.html` into a **database release** of the
workflow `onboarding_v2`, then loads it locally. Steps 1-5 change files; step 6 and 7 run two existing skills.

## Rules

- **Two counters.** The playback flow version (the argument) is the documentation version. The database version is a different number: take the
  highest `_VERSION_NO` in `packages/python/mckesson-onboard-db/migrations/versions/WFR_*.py` and add 1 (at the time of writing:
  version 7, `WFR_0008`, so the next release is **version 8**, `onboarding_v2_8`, `WFR_0009`). Say the number you chose.
- **Work on the current branch** (one branch per task; if it is `dev`, stop and ask for a new branch with `new-branch-from-dev`).
  Never commit or push: the user does that (or asks for `create-pr`). Say which files changed.
- **No full test runs, no itests, no migrations against a shared database.** The PR build runs them. Allowed: reading, editing, the
  test files of what you changed (`npx vitest run <file>`, the skill's own `tests/`), the
  generator of step 4, `ruff` if installed, and the two skills of steps 6 and 7.
- The **draft** SQL (`services/mckesson-onboard-workflow-runner/itests/db/`) is edited; a **frozen** folder
  (`packages/python/mckesson-onboard-db/migrations/releases/onboarding_v2_N/`) and an applied or committed revision never are. A frozen
  folder this run created, not yet committed, may be deleted and generated again when the draft changes after step 4.
- Reference data is **insert-only** in a release; an `UPDATE`/`DELETE` must be limited to the draft version or to rows the system
  user wrote (the generator refuses any other, see `itests/db/README.md`, "Rules of a release"). Never use `--allow-updates`
  without asking.
- **A changed existing reference row needs its own `UPDATE`.** Event definitions, event actions (`event_prerequisite_action`), adapters and
  document types are global, not per version, and the freeze turns every `ON CONFLICT DO UPDATE` into `DO NOTHING`. A row that an earlier release
  already inserted keeps its old content on dev and QA unless the draft has an explicit `UPDATE ... WHERE updated_by = <system user>` for it (see
  the DocuSign rows in `100_workflow_v2.sql`). Facts, steps, actions and milestones belong to the version and need nothing. Say in the report
  which global rows changed: a case still running an older version shares them.
- A step that must show a fact keeps working only if every fact it names still exists: after removing facts, grep the draft for each removed key.
- Also change `v2/190_publish_v2.sql` (it names the version) and the itests that read the draft (`itests/test_workflow_v2.py`, `test_step4_paths.py`, ...).
- Follow CLAUDE.md for anything new in code: logging (ADR-0005), third-party integrations (ADR-0011: one connector and one
  parser per vendor, an `adapter_operation` row), `@audited` on a route that changes a value. This skill mostly writes SQL.
- **The words and the behaviour of the tab are the words and the behaviour of the console.** Every answer a person can choose, every task title and
  every extra input (a form, a typed value) of a node of the tab is in the draft SQL as the tab words it, and does what the tab says (for example
  the Sales review answer "Modify the customer data and run the lookups again" asks for the data and restarts the lookups; it is not "Run the lookups
  again"). A difference is a gap row in step 2 and is fixed or listed for the user; it is never left because the old behaviour worked. Step 2 runs
  `scripts/check_labels.py` to find them.
- **The Workflow Test Console (WFC) is an exact replica of the tab.** Same task titles, same answers, same descriptions and helper texts, same roles, same order, and the same tags and tooltips: an open item carries the tab's badge (`TBD`, `TBD-UI` for the UI team, `FOR-DEV` for the dev team, from `badge:` in `<tab>_open_items.txt`; no badge means `TBD`), its owner (or "no owner yet") and its text as the tab's tooltip shows it (`Open item Qn (owner: X)`, the title, then one `\u2022` line per bullet; `For the dev team (Qn)` for `FOR-DEV`). The console shows the tag in front of the note (`TaskRow.tsx`). A difference is never kept because the engine cannot do it: it is listed for the user as a gap with the reason. Do not word anything of your own where the tab has wording.
- **The console shows every state the tab shows and fires every outcome the tab lets a tester play, not only the tasks.** The tab has decision nodes (a tester picks the outcome: for example the validation of an uploaded document: All validations pass, A validation fails, The validation service is unavailable), outside events (a webhook, a bounce, a timer) and state texts on a box or panel (`Waiting for upload`, `Validation in progress`, `Passed`, `Validation failed: upload again`). For each the console has a place that shows the state (read from the case's facts) and a button or event that plays the outcome (the documents of the team intakes: the state on the intake task in the User's Queue, the outcome buttons in the "Play an event" section, `PlayEventCard` and `TasksCards` in `WorkflowDetailView.tsx`; never a separate card). Something the simulation cannot do is said on the card, never left out silently.
- **The console asks only what the tab shows.** A form field a task asks for (`ask_values`, `ask_data`, identifiers) must be named on the tab. A field the tab does not list is not asked: the console shows the field list as an open item instead (a `TBD` item on the tab's node, added to the tab with the user's yes, then carried to the task by `check_open_items.py`). Step 2 lists every `ask_values` of the draft that the tab does not name.
- **While Fast forward plays, the console screen is frozen until everything is ready (only Stop stays clickable), as on the page. Only one overlay is drawn at a time: Fast forward's own overlay replaces the general "Working..." one (`lib/consoleFreeze.ts`), so two spinners never overlap. After any change to a console overlay, start a case and look at it.**
- **The controls of the tab are in the console too:** Fast forward (`FastForwardBar.tsx`, `lib/consoleFastForward.ts`), Restart, Step by step and Credit decline override. Step 2 lists any control of the tab the console lacks (read the tab's header and toolbar), as a gap for the user.
- **The User's Queue lists the tasks in the tab's order: by step (S01, S02, ... S48), and inside a step first come, first served** (the order the tasks were made; `lib/consoleTaskOrder.ts`). The same holds for any list of the console that the tab orders (the tab's queue panel is the reference).
- **The role of every task is the tab's role.** The tab names who does each task (`ROLES` in `<tab>_nodes.js`: its name and code; the signers of a packet are listed in `SIGN.<packet>.roles`). The draft gives the same people the same task, and the console's queue shows the tab's name for the role (`lib/consoleRoles.ts`, `TaskRow.tsx`), then the code the task holds.
- **The version tab is the source of truth, and the console is reconciled to it, never the other way round.** What the tab says is decided, open or closed is what the console shows.
- **Open items and decisions are part of the console.** The text a task shows under "NOT DECIDED YET" (`open_question` in the task action) is only for an item that is open on the tab, worded exactly as the tab words it (`Qn: <title>` and its bullets, as the tab's tooltip shows them; no paraphrase of your own): an item in `<tab>_open_items.txt`, on the nodes its `nodes:[...]` lists. An item the change log or the tab says is closed or decided (for example Q10 in v2.4) must not be shown; a plain note is not an open question and goes into the task context (`Note`), not into `open_question`. Step 2 lists every `open_question` of the draft, every `Qn` it names and every open item of the tab, and each one open on the tab has its note on its tasks while none that is closed has one.
- The tab, its change log and its open items are the specification. Where the tab is silent or an open item (`Qn`) is still open, do
  not invent a rule: list it for the user and keep the current behaviour.

- **The check scripts have unit tests** (`tests/test_scripts.py`: `python -m pytest .claude/skills/sree_release_wf/tests`, fixture files only, no database). Change a script, change its test in the same edit; run it once after the change (it takes seconds).

## Gaps found in earlier runs: look for each again, every run

Each line is a thing an earlier run of this skill missed or got wrong (v2.4). Find out in step 2 whether it is still a gap, and list it with the others.

1. **Open items and their tags.** Closed items shown (Q10), open items not shown, no tag, no owner, paraphrased text. The note is the tab's tooltip: tag (`TBD`, `TBD-UI`, `FOR-DEV`), `Open item Qn (owner: X)`, title, bullets. A new open item is added to the tab (with the user's yes) when a decision is missing (Q18: the fields of the team intake forms).
2. **Roles.** Signer roles of a packet (`SIGN.<packet>.roles`: Credit: primary, accounts payable, credit signatory; GPO: primary, business operations, GPO signatory), the case owner for the owner tasks, the tab's role name in the queue.
3. **Signing.** One document per signing request, no batch: no task title with "(N in one signing request)"; the signer task is titled as the tab titles it ("Signer: sign the Credit forms in DocuSign"); each document is confirmed by its own DocuSign webhook; the manual override and the decline webhook exist.
4. **Exception path.** Credit's "Needs more information (exception)", the exception tasks of the case owner and their "Resolved" answers (Credit, MDM, GPO), and for a failed task the lead's three answers (Terminate the case, Restart the task with a reason, Return to onboarding).
5. **Reminders.** The 48-hour task has both answers, including "still nothing at 72 hours: the link locks out".
6. **Customer data form.** Sales' "Modify the customer data and run the lookups again" asks for the data; the tab's separate "Customer data form" task exists (see item 14).
7. **Documents.** No step binds a rule's document list (the generic "Upload W-9" for the primary user was a leftover of v2.2); each team uploads only its own document (State pharmacy licence, Voided cheque). The questionnaire asks no field the tab does not name.
8. **Document validation in the console.** The states Waiting for upload, Validation in progress, Passed, Validation failed: upload again, and the state under the intake task in the User's Queue and the outcome buttons in "Play an event" (no separate section, the user asked for none); the unavailable service is said to be not simulated.
9. **Outside events and decision outcomes of the tab** (webhooks, bounce, timers, pricing, shell account number, the lookup outcomes): each is playable or shown; `check_playable.py` lists what is not.
10. **The tab's controls.** Fast forward (frozen screen, one overlay at a time, Stop stays clickable, collapsible), Restart, Step by step, Credit decline override.
11. **The queue.** User's Queue lists by step, then first come, first served.
12. **Defaults.** The Start tab's customer name is "Mother Mary 01" (the user's choice for local testing).
13. **Every step of this skill leaves no unrun check:** the PR build must pass after the release (ruff line length of new test names, the release-roles test knows every role the release names, the web tests that assert defaults).

14. **Customer data form.** Built: Sales' "Modify the customer data..." raises `command_center.customer_data.edit_requested` (fact `customer_data_edit_open`); the task "Customer data form: edit the data, then submit" answers Submit (`customer_data.corrected`, restarts S01) or Leave (`customer_data.edit_left`, restarts S01 so the review is raised again; the tab says "back to the review" without lookups: a known difference).
15. **Failed-task and close titles are the tab's:** "Credit task failed: the lead decides", "MDM task failed: the lead decides", "GPO enrollment failed: the lead decides", "Manufacturer Declaration failed: the lead decides", "Credit declined: Sales is told and decides", "Close the case: confirm that every manufacturer response has been received and the account is unblocked". `check_labels.py` finds the rest.
16. **HIBCC outcomes** ("HIN found: stored", "Several HINs found: the best one is stored", "No HIN: the system requests one itself") are simulated by the runner, not played in the console: list as a gap for the user each run.
17. **The console words outside events and validation outcomes as the tab does** (`lib/consoleEventLabels.ts`; the document buttons in "Play an event": "All validations pass" / "A validation fails: the member can upload again").
18. **Read-only team tasks** are titled as the tab titles them, first line only: "Technology: read the setup information (a read-only task)", "Customer Success: read the customer's setup and training information (a read-only task)"; the tab's bullets go into the context `Note`. `check_labels.py` prints the tab's whole multi-line title, so compare the first line only.
19. **Always-listed, never fixable here:** lookup outcomes (All fields present, HIN found, Several HINs, ...), Q11 and Q15 without a task, the missing controls, the two or three false hits of `check_roles.py`.
20. **Dropped by the user (2026-12-25): "ignore".** The "Play an event" section and the grid filter: do not list it as a gap again.
21. **"Play an event" shows when an event is ready to fire** (as the tab does): an event the running case is waiting for is marked ready (enabled, with the step or task that waits for it); one it is not waiting for is shown as not ready (disabled, or hidden by the grid filter, item 24), so a tester never fires an event out of turn. In step 2 open a running case and compare the card with the tab's outside-event nodes. Built: `outsideEventStates` in `lib/consoleEventLabels.ts` lists every outside event of the tab with its tab step and ready / not ready (waits for Step N); a new outside event of the tab is added to `EVENT_LABELS` and `EVENT_TAB_STEP` there. Look at it on a running case.
22. **Every event on the "Play an event" card is marked with the step it belongs to** (the step code and name, e.g. "S03 Step 3: Customer setup", from the step that waits for it: a grey tag in front of the button, `PlayEventCard` in `WorkflowDetailView.tsx`), as the tab places each outside event under its step. In step 2 check the card against the tab's steps; an event with no step tag is a gap.
23. **A section of the console is shown only when it has an item** (in general and after a grid filter): User's Queue (a task for a person), Needs your choice, Scheduled events, Play an event (an offered event or a document to validate), Documents the started steps need, Handoff readiness. An empty section is not drawn and has no "No ... " placeholder (`WorkflowDetailView.tsx`: the card returns `null`). Steps started and Case state are always shown. In step 2 filter the grid to a step with nothing in it and look for an empty card or placeholder text: each is a gap.
24. **The step filter follows the playback page's steps, in every section.** Ticking Step 3 (S03) also ticks its sub-steps S31 and S32 (`lib/consoleStepGroups.ts`), so the intake tasks show in the User's Queue; the ready / not-ready event list, the offered events and the document rows of "Play an event" show only what belongs to a ticked step (an event by its tab step number, a document by its step). In step 2 tick each step in turn (S02, S03, S41, S05) and check every section against the tab's step. **Every console change ships with a test that renders the console and ticks the filter** (`src/__tests__/workflowConsole.test.tsx`, "the step filter follows the playback page's steps"): a rule above without such a test is a gap. Run the web tests of the files you changed once (`npx vitest run <file>`).
25. **The User's Queue draws a box per role, as the tab's "Work queues" panel does** (`groupByRole` in `lib/consoleTaskOrder.ts`, `roleBoxNote` in `lib/consoleRoles.ts`, `data-testid="role-box"` in `TasksCards`): a header with the tab's name for the role, the code and the user type, a team role marked "a member of the team, assigned automatically", then the role's tasks in step order. The tab's other per-box details (the "Assigned to" line from `ROLES[r].who`, a colour per role) are still not built: list them as gaps and compare the panel `#queues` of the tab with the console each run. A test renders the queue and checks the box (`workflowConsole.test.tsx`).
26. **Fast forward offers only the steps still to do:** a step number whose steps have all finished is not in the "Fast forward to" list (`openTargets` in `lib/consoleFastForward.ts`; "End of the case" always stays; the list is kept as it was while a run plays). In step 2 run a case to the middle, open Fast forward and check the list against the page's control. A test covers it (`consoleFastForward.test.ts`).
27. **Nothing finished stays on the screen:** "Play an event" lists a team document only while something can be played on it (waiting for upload, validation in progress, validation failed); a passed one, or one not asked for yet, is not listed, so no row of greyed-out buttons remains after a step is done (its state stays on the intake task while that task is open). In step 2 finish a step and check that no row, button or card of it is left in any section; a test covers the documents (`workflowConsole.test.tsx`).
28. **The flow is compared, not only the words** (asked by the user: the console is an exact replica of the page in terms of the flow). Built: `scripts/check_flow.py` reads the page's `wait` and `fork` nodes, works out every flag a task waits for on its path, maps each flag to the draft fact that means the same (`FLAG_FACT`; a fact that implies another goes in `IMPLIED`), and checks the like task's conditions (its `when`, the facts they are made of, and its step's start fact). A task the draft raises before the page does is a gap row. It missed the Credit start for many runs because every other script compares only words. A new flag of the page is added to `FLAG_FACT`; the script says so. The user allows hidden markup in the playback page to map its nodes to runner steps, tasks and events (not added yet; it must not change what the page shows).
29. **Decided (2026-12-25): Credit starts as the page draws it**, after every team intake passed and the intake is classified (S41 waits for `intake_classified`, not for the Accounts payable intake alone; the milestone "Ready for credit review" too). `check_flow.py` reports it if it comes back.
30. **Case state is collapsible** (the heading opens and closes it, `Card collapsible` in `consoleParts.tsx`, as Fast forward is); a test covers it (`workflowConsole.test.tsx`).
31. **Fast forward reaches the end of a case** (found by `/sree_reviews`, 2026-12-25): it uploads the team documents of Step 3 that wait or failed, and each document of an open signing packet (S42, S45; `signingRows` in `lib/consoleSigning.ts`), so the simulated check and DocuSign's webhook follow; it never fires a `declined` event (`SKIPPED_EVENTS`). In step 2 run Fast forward to "End of the case" on a new case: a stop before the close is a gap.
32. **Signing is playable in "Play an event"**: a row per document still to sign, under its step, with "Signed: DocuSign confirms it" (`data-testid="signing-events"`). The engine's webhook confirms an uploaded version, so the console plays the signed document coming in; a webhook sent alone for a document never uploaded is refused. A new packet document of the tab is added to `SIGNING_PACKETS`.
33. **The queue sorts by the page's step, then the code** (`stepRank` in `lib/consoleTaskOrder.ts`: S03, S31, S32, S41..S48, S05, S06), never by the raw digits (S05 before S41 was wrong).
34. **Each task action is in the block of the step that raises it.** A task whose `when` is true only while a step runs (the Customer data form, raised at the Sales review of S01) must sit in that step's `VALUES` list: placed under a step that waits (S02 waits for the release), it is never created. In step 2 check every new task row's block against the step its `when` belongs to.
35. **A close ends the open work**: the close event (`command_center.onboarding.closed`) marks S06 done (the engine keeps the step changes of a close, `controller.py`) and cancels the tasks still open (the read-only notices included), keeping the queued notifications (`writes.py`). Check it in the console: after the close no task is left in the queue.
36. **Shared rows of a release** (found by `/sree_reviews`, 2026-12-25): six global event actions of release 7 changed in place and were never applied on dev and QA (the restarts' new forget lists, the Customer data form's, and the signer titles, which also broke version 6 cases). `check_release_rows.py` (step 5) lists them; the draft has the UPDATE block and positions 10 and 11 for the version 7 signer titles.

## 0. Stop the servers that are already running (first step, always)

Before anything is read or changed: `python .claude/skills/start-wfc/start_wfc.py --stop` and `powershell -NoProfile -File services/mckesson-onboard-workflow-runner/scripts/dev-stop.ps1`
(only what the script started is stopped; say which services were running). A running runner or console keeps the old workflow, holds connections to the database and hides a
change; step 6 resets the database and step 7 starts everything again.

## 1. Read the tab (fails here if the version is not in the page)

```bash
python -I .claude/skills/sree_release_wf/scripts/extract_flow_tab.py "docs/public/3.Workflow_Engine/0.Step_By_Step_Playback_For_All_Teams.html" <flow version> <scratchpad>/tab
```

**If it exits with 2 ("FAIL: the playback page has no tab for flow version ..."), the whole process stops here**: print its message
(it lists the tabs the page has), change nothing, do not go on to step 2, and tell the user to add the version to the playback page first.
Otherwise it writes the decoded flow page, its flow definition (`<tab>_nodes.js`: roles, nodes, who does what, what each step waits for),
`<tab>_open_items.txt` and `<tab>_change_log.txt`. Read the **change log of the tab first** (newest entries on top: what changed
against the tab before it, row by row), then the nodes of every step. Also extract the tab before it (for v2.4, v2.3) to compare.

## 2. Gap analysis against the draft

Read `services/mckesson-onboard-workflow-runner/itests/db/v2/100_workflow_v2.sql` (the steps, tasks, dependencies, actions, rules,
roles) and the reference scripts next to it (`040_data_fields`, `045_document_types`, `052_adapters`, `054_notifications`,
`056_events`, `071_onboarding_entities`). The draft is not plain v2.2: it also holds later changes, so compare it with the tab, not
with the old tab. For each change-log row and each node write one line: **already in the draft / change needed (file, step) /
needs new reference data (event, adapter operation, notification, data field, document type) / open item, left as is**.
Then run `python -I .claude/skills/sree_release_wf/scripts/check_labels.py <scratchpad>/tab/<tab>_nodes.js services/mckesson-onboard-workflow-runner/itests/db/v2/100_workflow_v2.sql`:
it lists the task titles and answer labels of the tab that the SQL does not carry word for word. Read every line: a real difference (a label, an input, a
behaviour the SQL lacks) becomes a "change needed" row; a line that only words the tab longer than the console needs (a trailing note) is not one. Also play
the tab's path in the console once the release is loaded (step 7), answer by answer, and compare what the person sees with the tab.
Run `python -I .claude/skills/sree_release_wf/scripts/check_open_items.py <scratchpad>/tab/<tab>_nodes.js <scratchpad>/tab/<tab>_open_items.txt services/mckesson-onboard-workflow-runner/itests/db/v2/100_workflow_v2.sql`: it lists each open item of the tab with its nodes, the `open_question` texts of the SQL that name it, and every `Qn` the SQL names that is not open on the tab (remove those) or `open_question` that names no item (move it to the context `Note`). An open item whose node is a system step or only the UI (no task) is listed for the user, not forced onto a task. Run `python -I .claude/skills/sree_release_wf/scripts/check_roles.py <scratchpad>/tab/<tab>_nodes.js services/mckesson-onboard-workflow-runner/itests/db/v2/100_workflow_v2.sql`: it compares the role of each tab task with the role of the like task in the draft and lists every difference (read each: a fuzzy title match can be a false hit; a real difference, such as a signer role the tab lists and the draft lacks, is a change needed). Check `SIGN.<packet>.roles` of the tab against the signer tasks by hand. Run `python -I .claude/skills/sree_release_wf/scripts/check_flow.py <scratchpad>/tab/<tab>_nodes.js services/mckesson-onboard-workflow-runner/itests/db/v2/100_workflow_v2.sql`: it lists every task the draft raises before the page lets it start (a wait or fork condition the draft does not have); each line is a change needed in the task's `when` or the step's start, unless the page itself is unclear (then list it for the user). Run `python -I .claude/skills/sree_release_wf/scripts/check_playable.py <scratchpad>/tab/<tab>_nodes.js services/mckesson-onboard-workflow-runner/itests/db/v2/100_workflow_v2.sql apps/web-internal/src`: it lists the decision outcomes, outside events and state texts of the tab that are in neither the draft SQL nor the console. Each line is a gap (a state the console does not show, an outcome it cannot fire) or an event the "Play an event" card already plays under another name (say which). Open the case in the console and look at every card against the tab's panels before saying the console matches. Also reconcile the open items (rule above): the open items of the tab against the `open_question` texts and the `Qn` named in the draft (comments too).
Show the table to the user and wait for a yes before editing (the user may drop a row).

## 3. Edit the draft

Edit the draft SQL and reference scripts for every "change needed" row. Keep each statement safe to run again (`ON CONFLICT`)
and inside the rules above. Keep the file's header comment true (the list of what each step does). A role or permission the new
tasks need is a separate Alembic revision, not part of the release: list it for the user. A new outbound call follows ADR-0011.

## 4. Freeze the release

If `--replaces` was not given, ask: *replace version N (a fix in the same sprint, retires N) or keep it published (a new sprint)?*

```bash
cd packages/python/mckesson-onboard-db
poetry run python -m mckesson_db.workflow_release --workflow onboarding_v2 --version <N> --name onboarding_v2_<N> [--replaces <K>] --note "<note>"
```

`100_workflow_v2.sql` must build the version you release. The command writes `migrations/releases/onboarding_v2_<N>/` and the
revision `WFR_000x`; read the revision docstring (the list of statements that change existing rows) and its `down_revision`.

## 5. Check without tests

- Exactly **one** Alembic head after the change (list every `revision` / `down_revision` in `migrations/versions`; the new
  revision revises the head of `dev`, not a stale one). If the head is not the one on `origin/dev`, fix the generated revision's `down_revision`.
- The frozen folder equals the draft with `DO UPDATE` turned into `DO NOTHING` (diff them; nothing else may differ).
- The shared event actions: `python -I .claude/skills/sree_release_wf/scripts/check_release_rows.py migrations/releases/onboarding_v2_<N-1>/100_workflow_v2.sql migrations/releases/onboarding_v2_<N>/100_workflow_v2.sql` (from `packages/python/mckesson-onboard-db`). Each row it lists keeps its old content on dev and QA: give it an `UPDATE` in the draft (system-user rows only), or, for a `complete_tasks` title, keep the old title and put the new one at a new position (a case on the older version still closes its task). Regenerate and run it again until it says ok. `itests/test_wfr_000x_*.py` asserts the rows after every release.
- `ruff check` and `ruff format --check` on the changed Python files, if `ruff` is installed (`poetry run ruff` in the runner project).
- Docs that name the version or the flow (`itests/db/README.md` "Releases so far", `CLAUDE.md` where it names the release) still hold;
  update the lines this release makes false.
- Print a short report: files changed, the version and revision, the rows left open, and what the user must still decide.

## 6. Reset the local database

Call the Skill tool: skill `reset-local-db` (the servers were stopped in step 0; stop them again if a fix restarted them). It drops and rebuilds `mckasson_dev` and publishes the **draft** (a laptop does not
apply the frozen release: `APPLY_WORKFLOW_RELEASES` is off).

## 7. Start the Workflow Test Console

Call the Skill tool: skill `start-wfc`. Print the URLs it gives and the path to walk: the same steps as the tab, in order, with the
rows of the change log as the checklist (each row is a thing to see in the console). A change that needs fixing means going back to
step 3 (and 4, deleting the uncommitted frozen folder first), then step 6 again.

## Last steps, always: reset the database and restart the services

Steps 6 and 7 are the last steps of every run, **including a re-run after a fix and a run that changed only the console (web-internal) or only the skill**: stop the services (`python .claude/skills/start-wfc/start_wfc.py --stop` and the runner's `dev-stop.ps1`), reset the database (`reset-local-db`, with `--confirm-name mckesson_dev` for a database of that name; the user's request to run this skill is the request to reset), start the services again (`start-wfc`), print the URLs and say what to look at. A run that stops before these two steps is not finished.
