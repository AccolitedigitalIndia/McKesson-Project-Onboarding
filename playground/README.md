# Document validation playground

A local page to try the `document-validation` skill (`.claude/skills/document-validation/`).

```bash
python playground/server.py          # then open http://127.0.0.1:8765
python playground/server.py --port 9000
```

Python 3.11+ and nothing else: the server uses the standard library and imports the skill's own
scripts, so the page always runs the code the skill runs.

| Tab | What it runs | Needs Claude? |
|-----|--------------|---------------|
| Validate documents | The whole skill, through `claude -p` in this repo. Upload files or pick synthetic samples, state the requirement or the type, give the application context (JSON) and the validation date. The 80 prepared cases are those of `evals/cases.json`: picking one fills the form and the result shows whether the run matched. | Yes: the Claude Code CLI on the PATH, signed in. A run takes a minute or more and counts against your Claude usage. |
| Catalog | `catalog.py`: the 6 requirements, the 14 types, and the time checks each type carries. | No |
| Date checks | `check_dates.py`: document date, statement date, most recent months, fiscal years, projection, each with presets (a gap, stale months, an off-cycle statement, a business with no full year yet). | No |
| Spreadsheet | `read_sheet.py`: what Claude is given for an `.xlsx` or `.csv` file (projections only). | No |
| Result shape | `validate_result.py` on JSON you paste or edit. The examples are those of `references/output-format.md`. | No |
| Fingerprint and memory | `fingerprint.py` and `ledger.py`: hash a file, see whether it is in the ledger, list or clear the ledger. | No |

Notes:

- **Developer tool only.** It listens on `127.0.0.1`, has no sign-in and is not part of the
  product. Do not deploy it. It is outside ADR-0005 and ADR-0007 for that reason: it has no
  routes in any service and uses no shared logging.
- **Synthetic documents only.** Files you upload are written to `playground/.uploads/<run>/`
  (git-ignored) for one run and deleted when it ends. Their contents go to Claude, as in any
  Claude Code session. Do not use real customer documents.
- A full run (`claude -p --permission-mode dontAsk`) may read its own upload directory and the
  skill, write only inside its upload directory, and run only the skill's scripts
  (`python .claude/skills/document-validation/scripts/...`). Everything else is refused. On
  macOS and Linux the Claude Code sandbox is also on; it is not available on Windows. One run at
  a time, and every POST needs the token of this server process (the page carries it). If Claude is refused a command, the affected checks come back
  undecided and the document is `needs_review`: the run fails safe, it does not guess.
- The ledger is the skill's own: `.claude/document-validation/ledger.jsonl` (git-ignored). A
  second run of the same file should report `identification: from_memory`. Only the type is
  reused: the verdict is decided again on every run. "Clear ledger" starts the memory again.
- The sample cases use the validation date 2026-12-15 and a synthetic application context.
  Leave what the case fills in. With no context, every check against the application is
  undecided and the result is `needs_review`: that is the designed answer.
- The catalog and its limits (90 days for a letter, the most recent full month, two fiscal
  years) are proposed and pending confirmation by Credit.
