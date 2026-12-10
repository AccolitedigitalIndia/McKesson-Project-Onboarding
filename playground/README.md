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
| Validate documents | The whole skill, through `claude -p` in this repo. Upload files or pick synthetic samples, set the expected type, duration and validation date. The prepared cases are those of `evals/cases.json` and show whether the run matched. | Yes: the Claude Code CLI on the PATH, signed in. A run takes a minute or more and counts against your Claude usage. |
| Date checks | `check_dates.py`: time checks per type, expiry, recency, period coverage (with presets for a gap, an overlap, a 6-month statement, a period that is too old). | No |
| Result shape | `validate_result.py` on JSON you paste or edit. | No |
| Fingerprint and memory | `fingerprint.py` and `ledger.py`: hash a file, see whether it is in the ledger, list or clear the ledger. | No |

Notes:

- **Developer tool only.** It listens on `127.0.0.1`, has no sign-in and is not part of the
  product. Do not deploy it. It is outside ADR-0005 and ADR-0007 for that reason: it has no
  routes in any service and uses no shared logging.
- **Synthetic documents only.** Files you upload are written to `playground/.uploads/<run>/`
  (git-ignored) for one run and deleted when it ends. Their contents go to Claude, as in any
  Claude Code session. Do not use real customer documents.
- A full run is allowed `Read`, `Write` and commands that start with `python` (Bash or
  PowerShell) and nothing else. If Claude is refused a command, the affected checks come back
  undecided and the document is `needs_review`: the run fails safe, it does not guess.
- The ledger is the skill's own: `.claude/document-validation/ledger.jsonl` (git-ignored). A
  second run of the same file should report `identification: from_memory`. "Clear ledger" starts
  the memory again.
- The sample cases use the validation date 2026-12-10. Leave the date the case fills in.
