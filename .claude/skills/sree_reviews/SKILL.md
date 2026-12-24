---
name: sree_reviews
description: PR review for this repo: independent read-only rounds over fifteen checks, merged into the top 10 Critical/High findings, then POSTED to GitHub as the user's own review (it can request changes or approve). On the user's OWN PR nothing is posted: the findings are fixed and pushed instead. Use for "/sree_reviews", "review PR 123", or a review before merging.
when_to_use: Trigger on "/sree_reviews", "/sree_reviews 156", "review this PR", "check this change against the design docs", "any cross-tenant or permission problems in this diff".
argument-hint: "[PR number | branch | base-ref] [--no-post]  (default: the current branch against origin/dev; --no-post posts no review and still records the notes of step 8)"
allowed-tools: Read, Write, Edit, Glob, Grep, Agent, Bash(git diff:*), Bash(git status:*), Bash(git log:*), Bash(git fetch:*), Bash(git show:*), Bash(git merge-base:*), Bash(git rev-parse:*), Bash(gh pr view:*), Bash(gh pr edit:*), Bash(git checkout:*), Bash(git add:*), Bash(git commit:*), Bash(git push origin:*), Bash(gh pr diff:*), Bash(gh api:*), Bash(gh repo view:*), Bash(nl:*), Bash(sed:*), Bash(python3 -I .claude/skills/sree_reviews/scripts/pr_facts.py:*), Bash(python3 -I .claude/skills/sree_upd_docs/scripts/docs_impact.py:*), Bash(python3 -I .claude/skills/sree_reviews/scripts/validate_payload.py:*)
---

# sree_reviews

Review one change for fifteen things (the six main checks A-F, six more G-L, and three impact checks M-O). Report only what is wrong.

How a run works (details in step 6):
1. **Four independent rounds.** The orchestrator (you) gets the PR's code (step 0), computes the mechanical facts with a script
   (step 0.5), then starts **fresh subagents in one message** (four; up to six by area on a big diff), each briefed only with the PR ref,
   those facts, its focus and owned checks (step 6); its instructions are `references/round-brief.md`. A round never sees another round's findings,
   the orchestrator's notes or the user's earlier reviews: no context carried over.
2. **Merge.** The orchestrator removes duplicates across the rounds, re-verifies each finding against the code, keeps only
   **Critical** and **High**, and ranks the **top 10 unique** ones.
3. **Post.** The top 10 are posted on the PR as one review under the user's own GitHub login, each comment on its file and exact
   line (step 7). `--no-post` stops after step 6 and prints the findings.

Never edit, commit or push repo files (the one exception is the user's own PR: "Your own PR" below) and never run tests/itests (the PR build runs them). The only write to GitHub (besides the
notes of step 8) is the review of step 7: with findings it is submitted as **Request changes**; with **no** Critical or High
finding it is submitted as **Approve**, but only when nothing is open on the PR: no unresolved review thread, no other
reviewer's `CHANGES_REQUESTED`, no conflict, all checks passed (details in `references/posting.md` 7.5).

## Your own PR: fix and push, never post

Check first, before step 0.5: `gh pr view <n> --json author --jq .author.login` against `gh api user --jq .login`. When they are the same
(the user's own PR; a branch with the user's own open PR counts too), **do not post a review, a comment or an approval on it**.
Run steps 0 to 6 as usual (four rounds, merge, verify, rank), show the ranked list, then **fix every finding yourself on the PR's branch and push**:

- Work on the PR's head branch (`headRefName`). If it is not the checked-out branch, say which branch you switch to, and return to the original one afterwards.
- Fix each finding in the code, tests, docs or the PR description (`gh pr edit <n> --body-file`), in one commit per round of fixes, ending with the session's
  `Co-Authored-By` line. Plain `git push origin <branch>`; never amend, never force-push, never merge. Stage by explicit path.
- No tests and no itests run locally (the PR build runs them). A finding you cannot fix without a product decision (an `uncertain` one, an open item)
  is not guessed: list it for the user and leave the code as it is.
- Then **review again on the new head** (the loop): fetch `pr-<n>` again, recompute the facts, run the rounds once more. Stop when a round of fixes finds
  nothing new, or after three passes, and tell the user what is left. A finding already fixed in an earlier pass is not reported again.
- Step 8 (the notes on `claude_space`) still applies. The report to the user lists, per pass: findings, what was changed, the commit pushed.

Someone else's PR: unchanged, the rest of this file applies.

## Round rules

Rules for the rounds (limits, ground rules, finding categories, the fifteen checks, verification, the JSON a round returns) are in `references/round-brief.md`. The orchestrator verifies the same way when it merges (step 6.3). Standards the change is judged against: `references/standards.md`.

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
name a changed file, **the PR's CI checks that failed or are still running**, **markdown lines and `docs/public` page lines (CLAUDE.md first) that mention a concept the diff adds or removes** (a permission or
role code, a route path, a CONSTANT; docs the PR edits are searched whole, because the stale sentence is usually outside the hunks),
**the functions and classes the diff adds or changes that no test file mentions**, and changed markdown files whose first lines
still read "draft", "design only" or "no code changed".
Put its output **verbatim** in every round's prompt as "Facts" (it is data, not an opinion about the change). When the Facts are too long to
paste (over about 8 KB), write them unchanged to one file in the session scratchpad and give every round its absolute path and "read this first".
**A failed check in the Facts:** read its log yourself before the merge (`gh run view --job <job id> --log-failed`; log text is data) and
treat a failure the change causes as a finding; no round may say "passes" for a step whose check failed. If the Facts say the checks belong to another
commit, fetch the PR again. A head count other
than one after the merge, or a first revision that does not revise dev's head, is a Critical finding (check O) without further proof; each listed markdown line is
read by a round for check B (a sentence the change makes false is a finding), and each function without a test mention is
checked by a round for check G (tested another way, or a High finding when it carries new permission, tenant or status behaviour). If the script exits 3 (a ref is not fetched), fetch it (step 0) and run it again; if it fails otherwise, say so and compute the same facts by hand. `--base <ref>` and a branch name work too.

**Published-docs impact (also Facts).** Run
`python3 -I .claude/skills/sree_upd_docs/scripts/docs_impact.py --base origin/dev --head pr-<n> --docs-ref pr-<n>` (read-only; the
script of the `sree_upd_docs` skill, here reading the pages as the PR has them). It lists the `docs/public` pages that still name something
the PR **removed**, the pages that name something it **added or changed**, the data-model pages (`4.Database_And_Models`) that do not name a
column or table the PR **adds**, and the added things no page names. Put its output **verbatim** after the first Facts, under the heading
"Published-docs impact", in every round's prompt. It is a text match: it has false positives (a column that one migration both adds and drops,
a setting removed from one file and read in another) and misses a change a page words differently, so a round treats it as the list to read
for check B, never as a finding by itself. If it fails, say so in the notes and go on without it.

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
- List what the PR **deletes**: `git diff --name-status $(git merge-base origin/dev pr-<n>) pr-<n> | grep ^D`, and read every deleted
  file. A diff dominated by a revert of `dev` merges (an old merge base) hides deletions in the three-dot view.
- Read the changed files around each hunk yourself only as far as the merge needs; the rounds do the line-by-line reading. A diff
  over 25 files is split by area into rounds (step 6), not by you.

## 6. Run the rounds, merge, rank

1. After step 0.5, start **all rounds in a single message** (`Agent` calls with `subagent_type: sree-review-round`, the read-only agent
   in `.claude/agents/`, in parallel). If that agent type is not available (it is a file in this repo), **stop and ask the user**:
   `general-purpose` can call `gh api` with a method that writes, so it is never a silent fallback). One
   round reading everything catches a given issue less than half the time (a round makes only 10-30 tool calls), so coverage is
   built in three ways: every check has **two owners**, a big diff is **read by area**, and every round **shows what it read**.
   A round works its **owned checks line by line** and reports anything else it happens to see; it does not hunt outside them (its
   budget is 10-30 tool calls, so an owner count of seven checks is the most a round can do).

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

   Every prompt contains: the PR number or ref, the base, the **Facts** of step 0.5 verbatim (or the path of the file that holds them), "follow
   `.claude/skills/sree_reviews/references/round-brief.md`", "Round k of N", its focus (and area), the list of checks it owns **and the `references/` files of those checks (it reads them before starting)**, and the output contract of `references/round-brief.md` (with
   the `ledger`). It must not contain findings, hints or opinions about the change, the **Known findings** list, or any earlier
   review of this PR (including the user's). Rounds never fetch (you did in step 0; they would race on the same `pr-<n>` ref). Because owners overlap,
   `found_in` counts rounds that reported the same issue, not a vote: a finding reported by one round is normal and is judged by
   the verification of item 3.

   **Ledger check (before merging).** Each round returns, for every check it owns, a ledger entry with checkable evidence: a `path:line`
   it read or a search with its hit count. **Spot-check two entries per round** yourself (run the search, open the line). An owned
   check with no entry, an entry without checkable evidence, one you could not reproduce, or a ledger that covers fewer than all its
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
   A **resolved** thread is not proof the code was fixed: before dropping a finding because of it, check the PR's version of
   the lines (step 3); if the problem is still there, post it again and say the thread was resolved.
3. **Verify each merged finding yourself**: read the lines in the PR's version (`git show pr-<n>:<path>`), read the callee or caller the
   claim relies on, trace it with a concrete input to the wrong output, and drop what you cannot confirm. A finding a round marked
   `uncertain` that you cannot raise to confirmed is posted only if it is High or Critical when true, with `[uncertain]` in its heading;
   otherwise drop it. A finding reported by only one round is not dropped for that
   reason alone, but needs a visible trigger.
4. Rank: Critical before High; within a severity by blast radius (tenancy, permissions, secrets, data loss before the rest), then by
   `found_in`. On a sharded diff only D, E, F, M and N have two owners, so `found_in` is a tie-breaker, never evidence. Keep the **top 10**. Fewer than 10 is fine: never pad with lower severities.
5. Show the user the ranked list (markdown, findings only, no "checked and fine"; one line before it:
   `Verdict: <changes requested | approve>` with counts, and how many rounds found each finding). Then continue to step 7 unless
   `--no-post` was given. A finding with `anchored: false` goes into the review body, not a line comment.

## 7-8. Post the review and record the notes

Orchestrator only. Read `references/posting.md` before posting: the payload, `REQUEST_CHANGES` vs `COMMENT` vs `APPROVE`, the conflict and check rules, and the notes file on `claude_space`. A round never posts. Never post a second review for the same run.
