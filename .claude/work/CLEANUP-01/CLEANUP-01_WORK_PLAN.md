# CLEANUP-01 backend-review
Work ID: CLEANUP-01
Ticket: CLEANUP-01
Sprint: 3
Short-desc: backend-review
Status: ready
Created: 2026-12-24   Updated: 2026-12-24
Requested by: the developer   Must agree: the developer
Provided material: none
Flags suggested: none

## Goal
The backend and database have open and unverified weaknesses: the December review read a branch 102 commits behind dev and ran no code. Produce a verified findings report for the backend and database as they are on dev, then fix every Critical and High finding. The repository is public, so the report is kept outside it. It has worked when each finding in the report has evidence at a named dev commit and a status, and each Critical and High one is fixed with a regression test that passes in the PR build.

## In scope / Out of scope
In:
- apps/mckesson-onboard-bff-customer, apps/mckesson-onboard-bff-internal
- services/mckesson-onboard-* (all), packages/python/* (all, including migrations)
- Re-check of the backend and database items of docs/codebase-review-2026-12.md and docs/ToDoBetter.html (all of them, including those marked fixed), and a review of backend and database code changed since commit b3efe46e
Out:
- Web apps and packages/js: not chosen for this sprint
- CI, Helm, Terraform, deploy jobs: not chosen. Gaps already seen (test suites not run in CI, no mypy on the BFFs) are listed in the report, not fixed
- Simulated adapters, mock senders, the stub rules engine: known gaps (knowledge/context/known-gaps.md)
- rule-engine, playground, plugins, scripts: not backend services or shared packages
- Changing open PRs (193, 121, 98): their authors' work
- Pipeline (OPS) items, and service-design (ARC) redesigns: ARC items are re-checked and reported, not fixed

## Acceptance criteria
- AC-01 (R-01, drafted) Given dev at a recorded commit, When the report is read, Then every backend or database item of the December review, including those marked fixed, has one status: still present, fixed, or no longer applies, each with a path and line, and its severity graded by A-03.
- AC-02 (R-02, drafted) Given each in-scope app, service and shared package, When the report is read, Then it lists the findings or "no finding", the files or themes examined, and what was not examined. Changed code is found by comparing the trees of b3efe46e and the recorded dev commit.
- AC-03 (R-03, drafted) Given any finding, Then it has an id, severity (Critical, High, Medium, Low), path and line, what goes wrong with which input or state, and how it was verified (code read, or failing test).
- AC-04 (R-04, confirmed by the developer) Given the finished work, Then the report is a local file outside the repository (d:\Mckasson\SRC\CLEANUP-01-report\CLEANUP-01_FINDINGS.md), and no commit, PR text, comment or claude_space file contains findings or attack detail.
- AC-05 (R-05, drafted) Given a Critical or High finding, When its fix PR is opened (including the combined PR of AC-06), Then it contains a regression test for the fixed behaviour that passes in the PR build; where the PR build does not run that package's tests, the report records the test as not run. A permission or tenancy fix has both an allowed and a refused test.
- AC-06 (R-06, drafted) Given Critical or High fixes that change a file also changed by open PR 193, 121 or 98 (checked again when the fix starts), Then those fixes are together in one separate PR whose description names the PRs it clashes with.
- AC-07 (R-07, drafted) Given a fix that changes the schema, a role or permission mapping, or an API response, Then its PR description says so and names any web caller it affects, and docs and contracts it makes false (access and visibility matrices included) are updated in the same PR.
- AC-08 (R-05, drafted) Given a Critical or High finding that cannot be fixed without a product or infrastructure decision, Then the report marks it not fixed with the reason and who must decide.
- AC-09 (R-08, drafted) Given any file, PR text or log output added by this work, Then it contains no secret, token, password, personal data or description of how to exploit a flaw.

## Areas and paths
apps/mckesson-onboard-bff-customer, apps/mckesson-onboard-bff-internal, services/, packages/python/. Priority order: service-to-service trust, authorization declarations, tenancy and visibility, roles and permissions, migrations, environment switches and mocks, PII in logs, secrets and config. Then correctness and concurrency elsewhere (large files: shared_api/schemas.py, configurator repository, user-service repository, runner executor/outbox.py).
Checklists to reuse: .claude/skills/sree_reviews/references, .claude/skills/diff-review, .claude/skills/python-code-quality, knowledge/context/lessons-learned.md.

## Contracts
No new contract is planned. A fix may change a route, schema, column or permission; R-07 applies.

## Rules that apply
CLAUDE.md and ADR-0005 (logging, no PII), ADR-0007 (route declarations, deny by default), ADR-0008 (tenancy), ADR-0011 (integrations), ADR-0012 (@audited). ADRs marked Proposed (0008 to 0013) describe intent: a finding does not rest on one alone when the code or an accepted rule does not support it. Unit tests in tests/, integration tests in itests/.

## Tests expected
AC-05: per fix, unit test in tests/ or integration test in itests/, run by the PR build. AC-01 to AC-04: your review of the local report. AC-09: scan of work files and PR text.

## Docs to update
No report in the repository. CLAUDE.md, docs/public pages and ADRs only where a fix makes them false.

## Migration
Needed: no
None is planned. If a Critical or High fix needs one, it is added with that fix, after the single head on dev at that time, with a downgrade; PR 193 also adds a revision, so AC-06 applies.

## Assumptions
- A-01 Known gaps and simulated adapters are not findings (confirmed by the developer, 2026-12-24)
- A-02 Dev, QA and local only code is reviewed; its severity reflects where it can run (confirmed by the developer, 2026-12-24)
- A-03 Severity: Critical = can be exploited or loses data in a deployed environment as configured today; High = a security, tenancy or data-integrity defect, or a sign-in, onboarding or task flow that fails, reachable by a normal or a hostile caller. A Critical or High rests on a traced code path; it is marked as read only when no test shows it (confirmed by the developer, 2026-12-24)
- A-04 CI and pipeline gaps are reported, not fixed (confirmed by the developer, 2026-12-24)
- A-05 Tests run in the PR build, not locally (confirmed by the developer, 2026-12-24)
- A-06 A fix that needs a redesign (ARC) or a product or infrastructure decision is reported, not made (confirmed by the developer, 2026-12-24)
- A-07 Fix Critical first; High findings not fixed by the end of sprint 3 stay listed as open (confirmed by the developer, 2026-12-24)
- A-08 Merging, deploy checks and promotion to QA stay the developer's normal process (confirmed by the developer, 2026-12-24)

## Open questions
None blocking.

## Requirement register
| id | requirement | priority | source | acceptance | test | status |
|---|---|---|---|---|---|---|
| R-01 | The report shall give a status for every backend and database item of the December review. | must | developer | AC-01 | report review | agreed |
| R-02 | The review shall cover every in-scope area and the code changed since b3efe46e. | must | developer | AC-02 | report review | agreed |
| R-03 | Each finding shall carry an id, severity, location, failure scenario and verification method. | must | developer, sree_reviews standards | AC-03 | report review | agreed |
| R-04 | The findings report shall be kept outside the repository. | must | developer | AC-04 | git status and PR review | agreed |
| R-05 | The work shall fix each Critical and High finding, with a regression test. | must | developer | AC-05, AC-08 | unit + itest | agreed |
| R-06 | Fixes that clash with PR 193, 121 or 98 shall be in one separate PR. | must | developer | AC-06 | PR review | agreed |
| R-07 | A fix that changes schema, permissions or an API shall be made and stated in its PR. | must | developer | AC-07 | PR review | agreed |
| R-08 | Nothing added by this work shall contain secrets, personal data or exploit detail. | must | ADR-0005, developer | AC-09 | privacy scan of work files and PR text | agreed |

## Risks
| risk | likelihood / impact | what we do about it | owner |
|---|---|---|---|
| The number of Critical and High findings is unknown and may exceed one sprint | high / high | Fix Critical first; report what is left unfixed | developer |
| Fixes that change permissions or APIs break web callers, which are out of scope | medium / high | Check callers for each changed contract and name them in the PR | developer |
| Open PRs that add migrations (193, 98) can leave two Alembic heads | high / high | Re-check heads before each fix PR; tell the PR author | developer |
| The repository is public, so a fix diff can itself reveal the flaw before it is deployed | medium / high | Neutral PR wording; merge and deploy fixes promptly | developer |
| auth-core, okta-client and rule-schema tests never run in CI, so a fix there is not proven by the PR build | high / medium | Record the test as not run in the report | developer |

## Split hints (for the planner; not decisions)
The report comes first and is not committed; fix units are defined only from its findings. Review can run in parallel by area. Fix PRs small, by area; clashing fixes in one PR (R-06).

## Evidence
| source (path or page) | what it says | effect on the ask |
|---|---|---|
| docs/codebase-review-2026-12.md, docs/ToDoBetter.html | about 85 items, 11 marked fixed, read at b3efe46e | baseline |
| .github/workflows/ci.yml | some package test suites and type checks are not run | listed in the report |
| knowledge/context/lessons-learned.md | known traps | review checklist |
| GitHub repository settings | visibility is public | report kept outside the repository |
| open PRs 193, 121, 98 | same migrations and bff-internal files | R-06 |
| knowledge/context/known-gaps.md | simulated adapters and mocks | out of scope |

## Coverage
| topic | state |
|---|---|
| 1 Problem and outcome | answered |
| 2 Users, roles and stakeholders | answered (the developer signs off) |
| 3 Scope and priority | answered |
| 4 Scenarios and acceptance | n/a (scenarios depend on the findings; each fix carries its own tests) |
| 5 Workflow and cases | n/a (no flow change planned) |
| 6 Data and contracts | answered |
| 7 Access, tenancy and security | answered |
| 8 Integrations | n/a (none added) |
| 9 User interface | n/a (web apps out of scope) |
| 10 Quality attributes | answered |
| 11 Rollout, environments and operations | answered (normal PR merge) |
| 12 Testing and verification | answered |
| 13 Docs and communication | answered |
| 14 Dependencies, assumptions and risks | answered |
| 15 Existing behaviour and conflicts | answered |

## Decisions
- 2026-12-24 Report first, then fixes (developer)
- 2026-12-24 Build on the December review (developer)
- 2026-12-24 Backend and database only (developer)
- 2026-12-24 Fix all Critical and High without picking per item (developer)
- 2026-12-24 Fixes clashing with open PRs: made now, together in one PR (developer)
- 2026-12-24 Behaviour-changing fixes are made without a separate approval (developer)
- 2026-12-24 Report was to be a new file under docs/; changed the same day: the repository is public, so the report stays off GitHub and fix PRs use neutral wording (developer)
