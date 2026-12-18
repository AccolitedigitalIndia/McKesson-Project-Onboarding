---
name: python-code-quality
description: Generic Python code-quality standards (typing, errors, async, data access, security, testing, readability) to apply when writing or reviewing any Python change. Use from python-reviewer and generic-code-reviewer, or when asked for a quality pass on Python code. Project-specific rules (auth, tenancy, logging, contracts) live in the python-reviewer agent and ADRs, not here.
tags:
  - python
  - code-quality
  - code-review
---

# Python code quality (generic standards)

Apply to changed code only unless asked for an audit. Project rules (ADR-0005 logging, ADR-0007 authz, ADR-0008 tenancy, test layout) are in `python-reviewer`; do not repeat them here, and do not flag what `ruff` or `mypy` already enforce — run them instead (`pnpm lint:python`, `ruff format --check`, mypy, pytest).

Severity: **Blocker** = wrong result, data loss, security hole. **Should fix** = real risk or maintenance cost. **Nit** = taste.

## 1. Correctness
- Mutable default arguments, late-binding closures in loops, shadowed builtins.
- Off-by-one, inclusive/exclusive range ends, empty-collection and `None` cases, integer vs float division.
- Naive vs timezone-aware `datetime`: store and compare UTC-aware values; no `datetime.utcnow()`.
- Money and exact quantities use `Decimal`, never `float`.
- Equality on floats, `is` on literals, `== None`, truthiness checks that treat `0`/`""` as missing.
- Resources opened without `with` (files, connections, locks, temp dirs).
- Check-then-act races (exists-then-insert, read-modify-write); prefer a constraint, `ON CONFLICT`, or a lock.

## 2. Typing and data modelling
- Public functions are fully annotated; no bare `Any`, no `# type: ignore` without a reason.
- Use `X | None`, `list[str]`, `Protocol`, `TypedDict`, `Literal`/`Enum` for closed sets instead of loose strings and dicts.
- Validate at the boundary (Pydantic), then pass typed objects inward; no raw dicts through three layers.
- Return one type, not "result or False/None/str".
- `dataclass(frozen=True)` or Pydantic models for value objects; avoid mutating arguments.

## 3. Error handling
- Catch the narrowest exception; no bare `except:`; `except Exception` only at a boundary that logs and re-raises or converts.
- Never swallow silently (`except: pass`). Re-raise with `raise ... from err` to keep the cause.
- Raise domain exceptions with an actionable message; do not use `assert` for runtime validation (stripped under `-O`).
- Do not use exceptions for ordinary control flow in hot paths; do not return error strings.
- `finally`/context managers for cleanup; no `return` inside `finally`.
- Partial failure: a multi-step write is atomic or compensated, never half-applied.

## 4. Async and concurrency
- No blocking calls (`requests`, `time.sleep`, sync DB driver, heavy CPU, file I/O) inside `async def`; use async clients or `run_in_threadpool`/`asyncio.to_thread`.
- Never fire-and-forget a task without keeping a reference and handling its exception.
- Every network call has a timeout; retries are bounded, with back-off, and only for idempotent operations.
- Independent awaits use `asyncio.gather`/`TaskGroup`; cancellation (`CancelledError`) is not swallowed.
- Shared mutable module state (caches, globals) is a bug under multiple workers; keep state in the DB or a store.
- Do not create a client/engine/session per call; build once, reuse.

## 5. Data access
- Parameterised queries only; no string-built SQL (f-string, `%`, `.format`), including `ORDER BY`/column names from input (allow-list them).
- N+1: no query inside a loop over rows; use joins, `selectinload`, or one `IN` query.
- Lists are paginated and bounded; no unbounded `SELECT *` or `.all()` on large tables.
- Transaction scope is explicit and short; no network call or slow work while holding a transaction open.
- Indexes exist for new filter/join columns; migrations are reversible or explicitly one-way, and safe on a populated table (no long lock, no NOT NULL without default/backfill).

## 6. Security (generic)
- Untrusted input never reaches `eval`, `exec`, `pickle`, `yaml.load` (use `safe_load`), `subprocess(shell=True)`, `os.system`, or a file path unchecked (path traversal: resolve and verify the base).
- SSRF: user-supplied URLs are validated against an allow-list before being fetched.
- Secrets, tokens and keys are not in code, logs, errors or URLs; compare secrets with `hmac.compare_digest`; randomness for tokens is `secrets`, not `random`.
- Hashing passwords uses a slow KDF (argon2/bcrypt/scrypt), not SHA/MD5.
- File uploads: size, type and name limits; never trust the client content type.
- Error responses do not leak stack traces, SQL or internal paths.
- New dependencies are pinned, maintained, and necessary.

## 7. Design and readability
- One function does one thing; flag functions over ~50 lines, >4 nesting levels, >5 parameters, or cyclomatic complexity that needs a diagram. Early returns beat deep nesting.
- Names say what, not how; no abbreviations that need a glossary; booleans read as `is_/has_/can_`.
- No duplicated logic copied a third time; extract it. Equally, no abstraction for a single use, no speculative parameters, no dead code or commented-out code.
- Magic numbers and repeated strings become named constants or config.
- I/O at the edges, pure logic in the middle: logic that can be a pure function is not buried in a route or a DB call.
- Comments explain why, not what; stale comments and TODOs without an owner/ticket are findings.
- Imports at top, no wildcard imports, no circular imports solved by in-function imports without a note.
- Prefer stdlib idioms: comprehensions where clear, `pathlib`, `enumerate`, `zip`, `dict.get`, f-strings, `functools`/`itertools`.

## 8. Performance (only when it matters)
- Accidental O(n²): membership tests on lists in loops (use `set`/`dict`), repeated string `+=` in loops, repeated regex compile.
- Large data is streamed/chunked, not loaded whole; generators over lists when the result is iterated once.
- Expensive pure calls are cached with a bounded cache, and the key includes everything the result depends on.
- Do not micro-optimise without a measured reason.

## 9. Tests
- New behaviour and every bug fix come with a test that fails without the change.
- Assert behaviour and outputs, not implementation calls; one reason to fail per test.
- Cover the edges: empty, `None`, boundaries, duplicates, error paths, permission-denied paths.
- No sleeps, wall-clock, randomness or network in unit tests; freeze time and inject dependencies.
- Tests are independent and order-free; fixtures clean up after themselves.
- Mock at the boundary (HTTP, clock, external service), not the code under test; a test that mocks everything proves nothing.
- Parametrise similar cases instead of copy-pasting.

## Reporting
For each finding: `file:line`, the problem, the concrete failure it causes, and a fix (a short snippet when it helps). Skip anything the formatter/linter handles. If nothing is wrong, say so — do not invent findings.
