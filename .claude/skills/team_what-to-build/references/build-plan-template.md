# The work plan (output of `/team_what-to-build`, input of `/team_start-build --plan`)

One markdown file: `.claude/work/<WORK_ID>/<WORK_ID>_WORK_PLAN.md`, next to the work's progress file (`.claude/skills/team_new-work/references/work-files.md`). It is **committed** with the work, by `/team_start-build`, on the work's first branch, so it travels with the PR. It is **the brief** that `/team_start-build` would otherwise collect in its own clarify step, plus the research behind it. The section names below are a contract: `/team_start-build` reads them by name. Do not rename or reorder the first block.

```markdown
# <WORK_ID> <short-desc>
Work ID: <WORK_ID>
Ticket: <MPL-1234, or none>
Sprint: <number, or unknown>
Short-desc: <lower-case-kebab, at most 40 characters, no ticket id>
Status: draft | ready
Created: <date>   Updated: <date>
Requested by: <who>   Must agree: <who signs it off>
Provided material: <transcript (file or link), acceptance criteria source, other documents; or none>
Flags suggested: <e.g. --single-pr, --confirm-pushes, or none>

## Goal
<one paragraph: the problem, who has it, what changes, how we will know it worked>

## In scope / Out of scope
In: <bullets>
Out: <bullets, each with the reason it is out>

## Acceptance criteria
Mark each `given` (it came from the developer, a ticket or a document, with its source, and is kept as written or reworded with the developer's yes) or `drafted` (written during the questions).
- AC-01 (R-01, given: MPL-1234) Given <state> When <action> Then <observable result>
- AC-02 ...

## Areas and paths
<apps, services, packages, migrations, docs the work touches, with the paths; what to copy from (the closest existing code, with its path)>

## Contracts
<routes (method, path, who may call), schemas (the model or Zod name and fields), events (and their `config.event_definition`), columns/tables, permissions (code, roles per environment), settings>

## Rules that apply
<the CLAUDE.md and ADR lines that bind this work: authz declaration, @audited, tenancy, logging with no PII, third-party integration framework, test layout, migration naming>

## Tests expected
<per acceptance criterion: unit (`tests/`), integration (`itests/`), UI, manual check, and the data/users the test needs>

## Docs to update
<pages of docs/public, ADRs, runbooks, CLAUDE.md lines>

## Migration
Needed: yes | no
<if yes: what changes (additive or breaking), backfill, downgrade, the order against the code>

## Assumptions
- A-01 <statement> (confirmed by <who>, <date>)

## Open questions
None blocking. (A non-blocking one: <question>, owner <who>, needed by <when>.)

## Requirement register
| id | requirement | priority | source | acceptance | test | status |
|---|---|---|---|---|---|---|
| R-01 | The system shall ... | must | developer / `path` / `page` | AC-01 | unit + itest | agreed |

## Risks
| risk | likelihood / impact | what we do about it | owner |
|---|---|---|---|

## Split hints (for the planner; not decisions)
<e.g. "the migration must land first", "docs can be a separate PR", "web and API are independent once the schema is in">

## Evidence
| source (path or page) | what it says | effect on the ask |
|---|---|---|

## Coverage
| topic | state |
|---|---|
| 1 Problem and outcome | answered |
| ... | n/a (no external system is called) |

## Decisions
<each decision taken during the questions, with the reason and the date; each contradiction between sources and how it was settled>
```

## Rules for filling it

- **Requirement text:** one "shall", the actor, the behaviour, the condition. No "fast", "easy", "user-friendly", "appropriate", "etc.", "as needed". A number or an observable result instead.
- **Every requirement** has an id (`R-nn`), a priority (`must`, `should`, `could`), a source, at least one acceptance criterion and a way to test it. A requirement with none of these is not in the register.
- **Acceptance criteria** are Given / When / Then, with real values from the hero customer where an example helps, and cover the happy path and the failure and permission paths of each must.
- **Ids are stable:** never renumber after the developer has seen them; a dropped one is marked `dropped`.
- **No secrets, no PII/PHI**; the hero customer's name is fine, a real customer's is not.
- `Status: ready` only when: no blank or "TBD", every topic in Coverage is `answered` or `n/a (reason)`, Open questions says "None blocking", each assumption is confirmed, and the developer said yes to "Is this exactly what to build?".

## How `/team_start-build` uses it (the contract)

With `--plan <WORK_ID>` (or a path to the file) it requires `Status: ready` (else it stops and says to finish the plan). It takes the ticket, sprint and short-desc from the header, the brief from Goal to Tests/Docs/Assumptions, the migration need from Migration, and the areas, rules and split hints as the analyst's report for its planner. It still asks anything left open, and it still shows the developer the plan to approve before any code is written.
