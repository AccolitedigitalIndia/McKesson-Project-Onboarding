# Testing standard: where tests live

One layout in every project, so anyone can find a test, run the fast ones alone, and keep the
database tests apart.

```
<project>/
  src/ (or app/, <package>/)
  tests/        UNIT: no database, no network, no running service
  itests/       INTEGRATION: needs a database, another service, or the full app
  testing/      (Python, optional) helper package both folders import (not tests)
  conftest.py   (Python, optional) project-root fixtures both folders use
```

A **project** is any folder with a `pyproject.toml` or a `package.json` (an app, a service, a
package). The two folders sit at the project root, side by side.

## What goes where

- **`tests/` (unit).** The test needs nothing outside the process. Fakes, mocks, in-memory stores and
  `httpx` against the app itself are all unit tests. It runs in `pnpm test` / `pnpm verify` on every
  PR.
- **`itests/` (integration).** The test needs PostgreSQL, another service, or the network (a
  throwaway database, `TEST_DATABASE_URL`, a running container). It runs with `test:int` in CI, where
  the service containers exist.

If a test opens a database, it is an integration test, however small it is.

## Rules

1. Unit tests in `<project>/tests/`, integration tests in `<project>/itests/`. No other test
   folder: not `integration/`, `int-test/`, `unit/`, `test/`, `e2e/` or `__tests__/`. Python names the integration folder `itests` (not `int-tests`) because a hyphenated folder cannot be imported.
2. `tests/` is flat or mirrors the source (`app/auth/session.py` is tested by `tests/auth/test_session.py`);
   never `tests/unit/`. Integration tests group by feature.
3. Names: Python `test_*.py`; TypeScript `*.test.ts` / `*.test.tsx`.
4. `tests/` and `itests/` do not import from each other. What both need goes in the project-root
   `conftest.py` or an importable `testing/` helper package (a helper that other projects also put on
   their `pythonpath` gets a name of its own, e.g. `session-login/support/`).
5. Each project has a `test` script (unit) and, if it has integration tests, a `test:int` script (`pnpm test:int` runs them all; `pnpm verify` runs both).
   In CI `REQUIRE_INTEGRATION=1` makes a missing database URL fail the run instead of skipping.
   The database wipe guards (throwaway database name, never `DATABASE_URL`) belong to the
   integration side only.
6. The JavaScript projects follow the same shape: `<project>/tests/` mirrors `src/`, and the Vitest
   `include` is `tests/**/*.test.{ts,tsx}`.

## Exceptions

Listed with a reason in `scripts/test-layout-exceptions.json`. Each one is a path prefix. An exception
needs a reason and, when it is temporary, the move that will remove it. Today:

- `apps/bff-customer/tests/evals/`: model evaluations that call Claude (`pnpm test:evals`).
  (`tests/logging_adr0005/` is an ordinary subfolder of `tests/`, not an exception.)
- `tests/` at the repo root: the `rule-engine/live` tests (to move into `rule-engine/tests/`).

Terraform `*.tftest.hcl` files stay in each module's `tests/` folder (the tool requires it); the check
looks only at Python and JavaScript/TypeScript tests.

## How it is enforced

`node scripts/check-test-layout.js` (`pnpm check:test-layout`) lists every test file that breaks a rule:

| Rule         | Catches                                                                                                                                                                   |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `misplaced`  | a test file whose first folder under its project is not `tests/` or `itests/`                                                                                             |
| `banned-dir` | a test under `integration/`, `int-test/`, `int-tests/`, `unit/` or `__tests__/`                                                                                           |
| `db-in-unit` | a Python file in `tests/` that reads `TEST_DATABASE_URL` or opens a connection or engine (text heuristic; comments and docstrings do not count; add a reviewed exception) |

CI runs it on every PR. A fourth rule, `stale-doc`, fails on a tracked Markdown file that names an old test path (`tests/unit/`,
`tests/integration/`, `int-test/`, `int-tests/`); dated plans under `docs/superpowers/` are skipped.

CI runs it with `--strict-py`: a Python test or a doc that breaks the standard fails the PR. The
JavaScript projects (`web-customer`, `web-internal`, `api-types`, `auth`, `ui`, `design-tokens`:
`__tests__/` and `test/` folders) have not moved, so their violations are only reported. Once they move,
CI switches to `--strict`.

## Adding a project

Create `tests/` (and `itests/` when needed) at the project root. Python: set
`testpaths = ["tests", "itests"]` in `pyproject.toml`, add `test` (`pytest tests`) and `test:int`
(`pytest itests`) scripts, put shared helpers in `testing/` and fixtures in the root `conftest.py`.
