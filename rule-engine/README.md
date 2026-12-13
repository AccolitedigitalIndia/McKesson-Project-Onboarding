# Rule engine

Runs the rules the rule service stores (`services/mckesson-onboard-rules`), as they are: plain-English markdown.
Conditions are CEL expressions, evaluated by CEL (`common-expression-language`).

## Architecture

```
 Claude Desktop (chat)                         Claude Cowork
        |  stdio (starts the server itself)           |  HTTP, POST /mcp
        v                                             v
 onboard_mcp.stdio                             onboard-mcp  (services/mckesson-onboard-mcp, :8005)
        \_____________________  ______________________/
                              \/
          build_mcp: 15 MCP tools (src/onboard_mcp/server.py)
          |                                        |
          | rule editing tools                     | engine tools (src/onboard_mcp/engine_tools.py)
          | list_rules, get_rule, validate_rule,   | list_runnable_rules, explain_rule, evaluate_rule,
          | create/update draft, submit ...        | evaluate_rule_text, evaluate_case_all_rules,
          |                                        | verify_rule, verify_rule_text
          v                                        v
   rule service (:8006)  <---- GET /rules, /rules/{id}/versions ----  rule-engine (this folder)
   services/mckesson-onboard-rules      latest approved version of each rule    |
   (PostgreSQL, approvals)     seed files if the service is down       |
                                                                       v
                                   +-------------------------------------------------------------+
                                   | live/engine.py     RuleSet: loads the rule markdown         |
                                   |                    evaluate / evaluate_case / verify        |
                                   | live/interpret.py  statement -> CEL condition + effect      |
                                   | CEL                evaluates the conditions                 |
                                   +-------------------------------------------------------------+
                                        uses, from services/mckesson-onboard-rules (not copied):
                                        onboard_rules.domain.format   parser
                                        onboard_rules.domain.catalog  facts and outcomes (YAML)
```

| Part | Where | Role |
|---|---|---|
| Rule service | `services/mckesson-onboard-rules` | Stores rules, versions and approvals. The engine reads approved versions only, never drafts. |
| MCP server | `services/mckesson-onboard-mcp` | Gives Claude its tools. Holds no rules and no business logic. Engine tools run the engine in a worker thread. |
| Engine | this folder, `live/` | Reads each statement, evaluates it with CEL, reports the outcome and the deciding statement. |
| Tests / CLI | `tests/test_live.py` (repo root), `verify.py` | Run the engine without Claude: tests against the seed rules, `verify.py` on a rule file or a stored rule. |

**Request flow for a stored rule** (`evaluate_rule monitored-path`)

1. Claude calls the tool with the rule id and facts.
2. `engine_tools.py` calls `RuleSet.load(ONBOARD_RULES_URL)`: `GET /rules` (all pages), then `GET /rules/{id}/versions` for each rule, keeping the newest approved version's markdown. The rule service refuses calls without its service key and the uid of the person reading, so the MCP server sends its `X-Service-Token` and the caller's `X-Actor-Uid` (`RuleSet.load(url, headers)`); `verify.py` and the playground read `ONBOARD_RULES_SERVICE_KEY` and `ONBOARD_RULES_ACTOR_UID` instead. If the service refuses or cannot be reached it uses the seed files and records that in `source`.
3. The engine parses the rule, reads each statement into a CEL condition, evaluates it against the facts and returns the outcome, the deciding statement and a `status`.
4. Claude describes the result. It does not decide anything itself.

**Request flow for pasted markdown** (`evaluate_rule_text`, `verify_rule_text`): the same, except the pasted text is parsed and added to the loaded rules under its own id (replacing a stored rule with that id for this call). Nothing is saved.

The rule set is rebuilt on every call, so edits that were approved are picked up at once. The cost is about 1 + N requests to the rule service per call.

## How it works

```
rule markdown
  -> onboard_rules.domain.format.parse_rule     the rule service's own parser
  -> live.interpret.compile_rule                each English statement read through the data catalog
                                                into a CEL condition and what it sets
  -> live.engine.decide / evaluate_case         CEL evaluates the conditions; outcome, deciding statement
```

- **Reading a statement.** A fact is recognised by its catalog label or alias (`annual spend`, `is a health
  system`), a value by the fact's type and allowed values, an outcome value by the outcome's allowed values.
  `If annual spend is more than $21,000,000, use the monitored path.` becomes the CEL condition
  `f.annual_spend > 21000000` and the effect `path = Monitored`. Anything the engine cannot be sure about is
  refused with a reason; nothing is guessed.
- **Rule kinds** (FORMAT.md): decision rules and data validations take the first statement that applies;
  data requirements collect from every statement that applies. `Otherwise` applies when nothing earlier did.
- **Lists.** A statement can read a list (`documents-per-archetype`), and a fact a list can supply
  (address group, from the license state) is looked up when it was not given.
- **Missing facts.** Each condition is evaluated by CEL twice: `sure` (true only on facts that were given)
  and `possible` (true if it could still hold). If a statement could not be judged and a later one answered,
  the status is `decided_without_all_facts` and the missing facts are listed.
- **A whole case.** `evaluate_case` runs every rule in dependency order; a firm outcome feeds the rules
  that use it (controlled-substance limits -> DEA registration; address check -> attestation request).

## How the markdown is processed

Everything is plain Python: regular expressions, line-by-line parsing and the catalog's YAML files.
There is no LLM, Markdown library or NLP model in the engine. Claude passes the markdown or the facts in
and describes the result; it does not decide anything.

| Step | Code | What it uses |
|---|---|---|
| 1. Structure | `onboard_rules.domain.format.parse_rule` (the rule service's own parser) | `^##\s+(.+?)\s*$` finds sections, `^\s*(\d+)\.\s+(.*\S)\s*$` finds numbered statements, the header block is read as key/value lines, the Examples table as pipe-delimited rows |
| 2. Vocabulary | `onboard_rules.domain.catalog` | `domain/catalog/facts.yaml` and `outcomes.yaml` (`yaml.safe_load`): every fact and outcome, its type, allowed values and aliases |
| 3. Meaning | `live.interpret.compile_rule` | Patterns (`re`) match each English statement against the catalog and produce a condition and an effect |
| 4. Evaluation | `live.engine` | CEL (`common-expression-language`) evaluates the conditions |

### Worked example: `monitored-path`

Input (`services/mckesson-onboard-rules/src/onboard_rules/seed/rules/monitored-path.md`, shortened):

```markdown
---
id: monitored-path
kind: decision rule
uses: [health_system, annual_spend]
produces: [path]
---
## Rule
1. If the customer is a health system, use the monitored path.
2. If annual spend is more than $20,000,000, use the monitored path.
3. Otherwise, use the automated path.

## Examples
| Example            | Health system | Annual spend | Path      |
| Just over the line | No            | $20,000,001  | Monitored |
```

**Step 1, `parse_rule`** returns a `Rule` object. The statements are still plain sentences and the table
cells are still strings; nothing understands "more than" yet.

| Field | Value |
|---|---|
| `id`, `name`, `kind`, `owner` | `'monitored-path'`, `'Monitored path for large accounts'`, `'decision rule'`, `'Sales Ops'` |
| `uses` / `produces` | `['health_system', 'annual_spend']` / `['path']` |
| `statements` | the three numbered lines, as strings |
| `examples` | `headers = ['Example', 'Health system', 'Annual spend', 'Path']`, `rows = [['Small clinic', 'No', '$2,000,000', 'Automated'], ...]` |

**Step 3, `compile_rule`** reads each statement through the catalog:

| # | English | Condition | Effect |
|---|---|---|---|
| 1 | If the customer is a health system, use the monitored path. | fact `health_system`, op `true` | `path = Monitored` |
| 2 | If annual spend is more than $20,000,000, use the monitored path. | fact `annual_spend`, op `gt`, value `20000000` | `path = Monitored` |
| 3 | Otherwise, use the automated path. | none (`head = otherwise`) | `path = Automated` |

How the words became those values:

- "is a health system" matched the catalog label of the yes/no fact `health_system`.
- "more than $20,000,000" matched the money type of `annual_spend`: "more than" became the operator `gt`,
  `$20,000,000` became `20000000`.
- "the monitored path" matched the allowed value `Monitored` of the outcome `path`.
- "Otherwise" became `head = otherwise`: it applies only when no earlier statement did.
- A statement the patterns cannot match is refused with a reason. Nothing is guessed.

**Step 4, evaluation.** Each condition is rendered as CEL, statement 2 as `f.annual_spend > 20000000`, and
run against the facts. The effect of the first statement that applies is the result (a decision rule takes
the first statement that applies; a data requirement collects from every one that applies).

**The Examples table** takes a separate path. `verify` converts each row's cells to typed values using the
catalog (`$20,000,001` becomes the number `20000001`, `No` becomes `False`), runs the row through the engine
and compares the outcome with the `Path` column.

## Verify: does this rule work?

```
markdown -> statements read into CEL -> test cases extracted from the Examples table
         -> each case run through the engine -> outcome compared with the row -> verdict
```

Each Examples row is one test case: the columns that are facts the rule uses are the inputs, the columns
that are outcomes it produces are the expected result. The verdict is `verified`, `failed` (an example
gives a different outcome: the statements and the example disagree) or `cannot_run`. Statements that no
example reaches are listed as untested.

```powershell
python -m venv .venv ; .\.venv\Scripts\pip install pyyaml common-expression-language pytest
.\.venv\Scripts\python verify.py path\to\rule.md   # a rule file
.\.venv\Scripts\python verify.py monitored-path    # a rule in the rule service
.\.venv\Scripts\python verify.py --all             # every rule in the rule service (add --seed for the seed files)
.\.venv\Scripts\python -m pytest -q ..	ests          # ..	ests	est_live.py, against the seed rules
```

## Playground: run a rule from a web page

`playground/` is a local page for trying a rule by hand. Pick a rule and the page shows one input per fact
in its `uses`, with a control that matches the fact's catalog type: a yes/no or choice dropdown, a state
list, checkboxes for `choices`, a date picker, or a number box. Press Execute to see the outcome, the
statement that decided it and the status. Facts left blank count as not given, and the page lists which
missing facts could change the answer. "Fill from an example" loads a row of the rule's Examples table and
checks the result against that row's expected outcome.

```powershell
.\.venv\Scripts\python playground\server.py          # rules from the rule service (seed files if it is down)
.\.venv\Scripts\python playground\server.py --seed   # seed files only
# open http://127.0.0.1:8010   (--port to change, --url or ONBOARD_RULES_URL for the rule service)
```

It uses only the standard library, binds to 127.0.0.1 and saves nothing. The JSON endpoints behind it are
`GET /api/rules`, `GET /api/rules/{id}` and `POST /api/rules/{id}/evaluate` with `{"facts": {...}}`.

The engine is served to Claude as MCP tools by `services/mckesson-onboard-mcp` (`src/onboard_mcp/engine_tools.py`; the rule-editor plugin carries the commands):
`list_runnable_rules`, `explain_rule`, `evaluate_rule`, `evaluate_rule_text`,
`evaluate_case_all_rules`, `verify_rule`, `verify_rule_text`. The MCP server offers them only with `ENVIRONMENT=local`, from this folder in a checkout (no environment variable sets the path). It reads the rules from `ONBOARD_RULES_URL`
(default `http://127.0.0.1:8006`) on every call and falls back to the seed files, saying so, if the
service is not reachable.

Use Python 3.12: `pyyaml` has no wheel for 3.15.

## Known limits

- The reading is pattern-based. New wording that the patterns do not cover is refused, not misread; the
  patterns then need extending (`live/interpret.py`) and the rule's examples confirm the reading.
- CEL evaluates the conditions. What a statement sets (a value, values added to a list, a list lookup) and
  the order statements apply in are handled by the engine, because CEL is an expression language only.
- CEL has no calendar-month arithmetic, so the start of a `within one year before` window is worked out in
  Python and passed to CEL as a value. The window includes the day exactly one year before.
- `A and B, or C` is read as `A and (B or C)`. No example in `license-address-check` tests the other reading.
- Outcomes of type number, money, text and date cannot be set yet (no rule needs it).
- Rules with `pending` catalog entries are refused, as FORMAT.md says they must not go live.
