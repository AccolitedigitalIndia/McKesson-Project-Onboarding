---
name: sree_reviews
description: PR review for this repo. Runs independent review rounds (four, or up to six by area on a big diff) (each with no knowledge of the others) over fifteen checks - code quality, design-doc violations (every markdown file), edge-case bugs, UI-to-backend breaks, cross-tenant access, RBAC, test adequacy, security, Temporal safety, deploy/config, PR hygiene, UI quality, workflow task assignment, case/task queue logic, dev/QA deployment breakage - merges them into the top 10 unique Critical and High findings, and posts them on the PR as the user's own line-anchored review. Use when the user says "sree_reviews", "review this PR", "review PR 123", or asks for a review before merging.
when_to_use: Trigger on "/sree_reviews", "/sree_reviews 156", "review this PR", "check this change against the design docs", "any cross-tenant or permission problems in this diff".
argument-hint: "[PR number | branch | base-ref] [--no-post]  (default: the current branch against origin/dev; --no-post shows the findings and posts nothing)"
allowed-tools: Read, Write, Glob, Grep, Agent, Bash(git diff:*), Bash(git status:*), Bash(git log:*), Bash(git fetch:*), Bash(git show:*), Bash(git merge-base:*), Bash(git rev-parse:*), Bash(gh pr view:*), Bash(gh pr diff:*), Bash(gh api:*), Bash(gh repo view:*), Bash(nl:*), Bash(sed:*), Bash(python3 -I .claude/skills/sree_reviews/scripts/pr_facts.py:*)
---

# sree_reviews

Review one change for fifteen things (the six main checks A-F, six more G-L, and three impact checks M-O). Report only what is wrong.

How a run works (details in step 6):
1. **Four independent rounds.** The orchestrator (you) gets the PR's code (step 0), computes the mechanical facts with a script
   (step 0.5), then starts **fresh subagents in one message** (four; up to six by area on a big diff), each briefed only with the PR ref,
   those facts, its focus and owned checks (step 6) and the instructions of steps 0-5. A round never sees another round's findings,
   the orchestrator's notes or the user's earlier reviews: no context carried over.
2. **Merge.** The orchestrator removes duplicates across the rounds, re-verifies each finding against the code, keeps only
   **Critical** and **High**, and ranks the **top 10 unique** ones.
3. **Post.** The top 10 are posted on the PR as one review under the user's own GitHub login, each comment on its file and exact
   line (step 7). `--no-post` stops after step 6 and prints the findings.

Never edit, commit or push repo files and never run tests/itests (the PR build runs them). The only write to GitHub (besides the
notes of step 8) is the review of step 7: with findings it is submitted as **Request changes**; with **no** Critical or High
finding it is submitted as **Approve**.

## Ground rules (every round, every check)

1. **Get the diff and read the PR description and commit messages for intent.** The stated intent is what the code is checked against.
2. **Read the surrounding code for each changed function**, because a diff alone hides callers and invariants: the whole function, its callers, its sibling routes and its tests.
3. **Verify every candidate finding before reporting it** (step 4): re-read the exact lines, trace a real caller or input, and drop what cannot be confirmed.
4. **Trace the claim with a concrete input and show the wrong output.** The `detail` of a finding names the input or state and the
   output or behaviour that is wrong (for example "a Provider Solutions lead assigns a McKesson-tenant specialist: the call
   returns 200, it should be `unknown_assignee`").
5. **Read the actual callee or caller rather than guessing from names.** A function called `visible_x` or `is_safe` is opened and read
   before a finding relies on what it does.
6. **Drop anything you cannot substantiate, or label it uncertain.** A claim that cannot be traced to code you read is dropped. One that
   is plausible but not provable from the repo (it depends on data, a deployment or a caller outside it) is kept only with
   `"confidence": "uncertain"` and the missing evidence named in `detail`.

## Finding categories (what every round looks for, in any check)

Each finding is tagged with one of these in its `area`; the checks A-O below say where to look.

- **Correctness**: off-by-one errors, null or empty handling, a wrong operator, unhandled error paths, race conditions (checks C, I).
- **Security**: injection, missing authorization checks, secrets in code, unsafe deserialization (checks E, F, H).
- **Behavior change**: a changed return type, a broken caller, API or schema compatibility (checks D, J, N).
- **Tests**: new logic without tests, tests that cannot fail (check G).
- **Resources**: leaks (connections, files, clients, tasks), N+1 queries, unbounded loops or lists (check C).

## 0. Get the PR's code locally (first step, for a PR number or a branch other than the current one)

The diff alone is not enough: read whole files, callers and sibling routes, not only the changed lines.

- **Default: fetch only.** `git fetch origin dev` and `git fetch origin pull/<n>/head:pr-<n>` (a branch: `git fetch origin <branch>`).
  Read with `git show pr-<n>:<path>` and `git diff origin/dev...pr-<n>`. The user's checkout, branch and files stay untouched:
  never `git checkout`/`switch`/`reset` and never stash for a review.
- **Worktree only when lint or type checks must run on the PR's code** (ruff, mypy; never tests or itests): ask the user first
  and name the folder (`git worktree add <folder> pr-<n>`); remove it afterwards only if you created it and the user agrees.
- **Someone else's PR**: never commit, push to it or change its branch; the only thing written to it is the review of step 7
  (the user asked for that when they invoked this skill). Say in the report which ref and commit
  (`git rev-parse --short pr-<n>`) was reviewed.
- Reviewing the current branch (nothing given): no fetch of a PR is needed; use step 1.

## 0.5 Compute the mechanical facts (orchestrator, before the rounds)

Things a script can decide are not left to a round's memory. For a PR number run
`python3 -I .claude/skills/sree_reviews/scripts/pr_facts.py <n>` (read-only; needs `pr-<n>` and `origin/dev` from step 0). It prints:
the Alembic heads of `origin/dev` and of the PR, the revisions the PR adds, **the heads dev would have after the merge**
(exactly one is required) and whether the PR's first revision revises dev's current head, markdown files outside the diff that
name a changed file, **markdown lines (CLAUDE.md first) that mention a concept the diff adds or removes** (a permission or
role code, a route path, a CONSTANT; docs the PR edits are searched whole, because the stale sentence is usually outside the hunks),
**the functions and classes the diff adds or changes that no test file mentions**, and changed markdown files whose first lines
still read "draft", "design only" or "no code changed".
Put its output **verbatim** in every round's prompt as "Facts" (it is data, not an opinion about the change). A head count other
than one after the merge, or a first revision that does not revise dev's head, is a Critical finding (check O) without further proof; each listed markdown line is
read by a round for check B (a sentence the change makes false is a finding), and each function without a test mention is
checked by a round for check G (tested another way, or a High finding when it carries new permission, tenant or status behaviour). If the script fails, say so and compute the same facts by hand.

**Known findings (orchestrator only).** Run `python3 -I .claude/skills/sree_reviews/scripts/pr_facts.py <n> --known`. It lists the signed-in
user's earlier review comments on the PR, each with its state (resolved or open; answered by the user, replied by others, or no
reply). This list is **never** put in a round's prompt (the rounds stay independent); it is used at the merge (step 6, item 2b).

## 1. Get the change

- `$ARGUMENTS` is a PR number: `gh pr view <n> --json title,body,baseRefName,headRefName,files` and `gh pr diff <n>`; if
  `gh` fails, diff `origin/<base>...pr-<n>` from the ref fetched in step 0.
- `$ARGUMENTS` is a branch or ref: `git diff origin/dev...<ref>`.
- Nothing given: `git diff origin/dev...HEAD` (fetch `origin dev` first), plus `git status` for uncommitted files.
- Empty diff: say so and stop.
- Read the PR title, description and the commit messages: the stated intent is what the code is checked against.
- Read every changed file in full around each hunk, not only the diff lines. For a diff over ~40 files, or one that crosses
  backend and frontend, split the work between parallel read-only subagents by area and merge their findings.

## 2. Load the standards the change is judged against

Always read `CLAUDE.md`. Then read `references/standards.md` once: it lists the generated context documents in `knowledge/context/`, the ADRs to read by what the diff touches, and the rule for design-doc violations.

## 3. The fifteen checks

Run all of them; do not stop after the first few findings. The detail of each check is in `references/`: **a round reads the file of every check it owns before starting it** (and only those).

| Check | What | Read |
|---|---|---|
| A | Code quality | `references/code-quality.md` |
| B | Design docs | `references/code-quality.md` |
| C | Edge-case bugs | `references/code-quality.md` |
| D | UI-to-backend integration | `references/code-quality.md` |
| E | Cross-tenant data access (ADR-0008) | `references/security-and-access.md` |
| F | Role-based access (ADR-0007) | `references/security-and-access.md` |
| G | Test adequacy | `references/code-quality.md` |
| H | Security (beyond tenancy and permissions) | `references/security-and-access.md` |
| I | Temporal and workflow safety (ADR-0010) | `references/workflow-and-deploy.md` |
| J | Deploy and configuration | `references/workflow-and-deploy.md` |
| K | PR hygiene | `references/code-quality.md` |
| L | UI quality | `references/code-quality.md` |
| M | Workflow-engine task assignment (impact check) | `references/workflow-and-deploy.md` |
| N | Case and task queue logic (UI and BFF impact check) | `references/workflow-and-deploy.md` |
| O | Will it break the dev or QA deployment? | `references/workflow-and-deploy.md` |

The `react-code-quality` and `python-code-quality` skills hold the language checklists; read the one that matches the files you review (Python: A, C, G, H; React/TS: A, D, L). Anything a script can decide is in `scripts/` (`scripts/pr_facts.py`, `scripts/gen_context.py`; step 0.5), not in a round's memory.

## 4. Verify before you report

- Re-read each finding's exact lines (`nl -ba <file> | sed -n 'a,bp'`) and cite `path:line`. No approximate line numbers.
- Trace the claim to a real caller or input, and write the concrete input and the wrong output into the finding. Open the callee
  or caller and read it; never infer behaviour from a name. If no caller can reach the bad state, drop the finding or mark it a nit.
  If you cannot substantiate it either way, drop it, or keep it with `"confidence": "uncertain"` and say what is missing.
- Do not report formatting, import order, naming taste, or anything a linter already catches.
- Do not report a pre-existing bug the change did not touch, unless the change relies on it; if you mention one, label it
  `pre-existing`.

## 5. What a round returns

A round (subagent) returns **only** one JSON object, no prose, and posts nothing:
`{"findings": [<finding>...], "ledger": {"<check letter>": "<what it read or searched, one line, naming files>"}, "notes": ["<note>", ...]}`.
`ledger` has one entry for every check the round owns (step 6); it is how the orchestrator sees that a check was really worked. `notes` (at most 5, one sentence each, plain text) says what the
round lacked or found hard: knowledge it had to build or could not find, a check of the fifteen that had no good home for
something it saw, a context document that was stale or missing, a file it could not read. No finding text, no secret, no
person's name or email, no PR text copied. `[]` when there is nothing to say. Each finding:

```
{"severity": "Critical|High", "area": "quality|design|edge case|correctness|behavior change|resources|UI-BE|tenancy|RBAC|tests|security|workflow|deploy|PR|UI",
 "path": "<repo path>", "line": <line in the PR's version of the file>, "claim": "<one line>",
 "detail": "<what is wrong, the concrete input, state or caller that triggers it and the wrong output, 2-4 sentences>", "confidence": "confirmed|uncertain", "fix": "<smallest fix>"}
```

Severities (nothing below High is reported; drop nits, taste and pre-existing bugs the change does not rely on):
**Critical** = cross-tenant access, a missing or wrong permission, a secret or PII leak, data loss/corruption, a broken
contract, a workflow replay break, an outage, a failed dev or QA deployment (including two Alembic heads).
**High** = a real bug on a reachable edge case, a design/doc violation you can quote, a missing test for new security or
permission behaviour.
`line` must be a line of the new file that appears in the PR diff when one exists (an added or context line); otherwise the
nearest changed line of the same file. A round with nothing Critical or High returns `"findings": []`.

## 6. Run the rounds, merge, rank

1. After step 0.5, start **all rounds in a single message** (`Agent` calls, general-purpose, read-only, in parallel). One
   round reading everything catches a given issue less than half the time (a round makes only 10-30 tool calls), so coverage is
   built in three ways: every check has **two owners**, a big diff is **read by area**, and every round **shows what it read**.
   Each round also keeps the baseline (steps 0-5: it reports anything it sees in any check) but works its **owned checks line by
   line before anything else**.

   **Small diff** (the Facts say `single area`, 25 changed files or fewer): **four rounds**, each check owned by two of them:
   - Round 1, **security and access**: E, F, H, M, plus C, G, K.
   - Round 2, **correctness and edge cases**: C, D, I, N, plus B, E, L, O (and every upstream status mapping, check N last bullet).
   - Round 3, **impact**: M, N, O, J, plus A, F, H, I (walk each role through each filter; every sibling path of a changed rule;
     the migration, secret and rollout steps for dev and QA).
   - Round 4, **docs, tests and hygiene**: A, B, G, K, L, plus D, J (every markdown line of the Facts, the tests that would fail
     without the change, the PR description against the diff).

   **Large diff** (the Facts say `sharded`: more than 25 changed files): the Facts list up to three areas. For **each area** start
   **two rounds**, so up to six: a **code** round owning A, C, D, E, F, H, I, J, M, N, O and a **review** round owning B, D, E, F,
   G, K, L, M, N (so D, E, F, M, N are owned twice per area). A round reads **its area's files in full** and may read other files
   only to trace a caller, a sibling path or a test; a finding can be anywhere. Give every round the whole file list and its area.

   Every prompt contains: the PR number or ref, the base, the **Facts** of step 0.5 verbatim, "read
   `.claude/skills/sree_reviews/SKILL.md` and follow steps 0-5, but do not start further subagents, do not post anything and
   do not run tests", "Round k of N", its focus (and area), the list of checks it owns **and the `references/` files of those checks (it reads them before starting)**, and the output contract of step 5 (with
   the `ledger`). It must not contain findings, hints or opinions about the change, the **Known findings** list, or any earlier
   review of this PR (including the user's). Rounds fetch the PR ref themselves if it is missing. Because owners overlap,
   `found_in` counts rounds that reported the same issue, not a vote: a finding reported by one round is normal and is judged by
   the verification of item 3.

   **Ledger check (before merging).** Each round returns, for every check it owns, a one-line ledger entry naming what it read or
   searched. An owned check with no entry, an entry that names no file or search, or a round whose ledger covers fewer than all its
   owned checks counts as **skipped**. Re-run that round **once**, telling it only which checks lack evidence ("work A, G: no
   file or search shown"), never a finding. A check still skipped is recorded in the notes (step 8) and mentioned in the report;
   it does not block posting, but an **approval** (step 7.5) needs every owned check evidenced.
2. Merge the `findings` of all the answers (their `notes` go to step 8). Two findings are the **same** when they name the same root cause in the same file within about 10
   lines, or the same root cause across files (for example one missing permission on a route and its proxy). Keep the clearest
   wording, the more precise line and the higher severity; record `found_in` = how many rounds reported it.
2b. **Known findings.** Compare each merged finding with the known list. A finding whose root cause matches a **resolved** or
   **answered** thread is not posted again: list it under "already answered" in the report to the user (with the thread's state),
   and it does not count toward the verdict. One that matches an **open, unanswered** thread is not posted twice either: say it
   is still open. Only a finding with new evidence (a new commit changed the code it names) is posted again.
3. **Verify each merged finding yourself**: read the lines in the PR's version (`git show pr-<n>:<path>`), read the callee or caller the
   claim relies on, trace it with a concrete input to the wrong output, and drop what you cannot confirm. A finding a round marked
   `uncertain` that you cannot raise to confirmed is posted only if it is High or Critical when true, with `[uncertain]` in its heading;
   otherwise drop it. A finding reported by only one round is not dropped for that
   reason alone, but needs a visible trigger.
4. Rank: Critical before High; within a severity by `found_in` (descending), then by blast radius (tenancy, permissions,
   secrets, data loss before the rest). Keep the **top 10**. Fewer than 10 is fine: never pad with lower severities.
5. Show the user the ranked list (markdown, findings only, no "checked and fine"; one line before it:
   `Verdict: <changes requested | approve>` with counts, and how many rounds found each finding). Then continue to step 7 unless
   `--no-post` was given.

## 7-8. Post the review and record the notes

Orchestrator only. Read `references/posting.md` before posting: the payload, `REQUEST_CHANGES` vs `COMMENT` vs `APPROVE`, the conflict and check rules, and the notes file on `claude_space`. A round never posts. Never post a second review for the same run.
