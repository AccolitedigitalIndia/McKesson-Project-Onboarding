# Testing standard: where tests live

One layout in every project, so anyone can find a test, run the fast ones alone, and keep the
database tests apart.

```
<project>/
  src/ (or app/, <package>/)
  tests/        UNIT: no database, no network, no running service
  int-tests/    INTEGRATION: needs a database, another service, or the full app
  conftest.py   (Python, optional) fixtures and helpers both folders use
```

A **project** is any folder with a `pyproject.toml` or a `package.json` (an app, a service, a
package). The two folders sit at the project root, side by side.

## What goes where

- **`tests/` (unit).** The test needs nothing outside the process. Fakes, mocks, in-memory stores and
  `httpx` against the app itself are all unit tests. It runs in `pnpm test` / `pnpm verify` on every
  PR.
- **`int-tests/` (integration).** The test needs PostgreSQL, another service, or the network (a
  throwaway database, `TEST_DATABASE_URL`, a running container). It runs with `test:int` in CI, where
  the service containers exist.

If a test opens a database, it is an integration test, however small it is.

## Rules

1. Unit tests in `<project>/tests/`, integration tests in `<project>/int-tests/`. No other test
   folder: not `integration/`, `int-test/`, `test/`, `e2e/` or `__tests__/`.
2. Mirror the source in `tests/` (`app/auth/session.py` is tested by `tests/auth/test_session.py`).
   Integration tests group by feature.
3. Names: Python `test_*.py`; TypeScript `*.test.ts` / `*.test.tsx`.
4. `tests/` and `int-tests/` do not import from each other. What both need goes in the project-root
   `conftest.py` or a `testing/` helper module.
5. Each project has a `test` script (unit) and, if it has integration tests, a `test:int` script.
   The database wipe guards (throwaway database name, never `DATABASE_URL`) belong to the
   integration side only.
6. The JavaScript projects follow the same shape: `<project>/tests/` mirrors `src/`, and the Vitest
   `include` is `tests/**/*.test.{ts,tsx}`.

## Exceptions

Listed with a reason in `scripts/test-layout-exceptions.json`. Each one is a path prefix. An exception
needs a reason and, when it is temporary, the move that will remove it. Today:

- `apps/bff-customer/tests/evals/`: model evaluations that call Claude (`pnpm test:evals`).
- `tests/` at the repo root: the `rule-engine/live` tests (to move into `rule-engine/tests/`).

Terraform `*.tftest.hcl` files stay in each module's `tests/` folder (the tool requires it); the check
looks only at Python and JavaScript/TypeScript tests.

## How it is enforced

`node scripts/check-test-layout.js` (`pnpm check:test-layout`) lists every test file that breaks a rule:

| Rule         | Catches                                                                                    |
| ------------ | ------------------------------------------------------------------------------------------ |
| `misplaced`  | a test file whose first folder under its project is not `tests/` or `int-tests/`           |
| `banned-dir` | a test under `integration/`, `int-test/` or `__tests__/`                                   |
| `db-in-unit` | a Python file in `tests/` that opens a database (text heuristic; add a reviewed exception) |

CI runs it on every PR. It is report-only while the existing tests are moved, project by project;
after the last move it runs with `--strict` and a PR that breaks the standard fails.

## Adding a project

Create `tests/` (and `int-tests/` when needed) at the project root. Python: set
`testpaths = ["tests"]` in `pyproject.toml` and add a `test:int` script that runs `int-tests`.
