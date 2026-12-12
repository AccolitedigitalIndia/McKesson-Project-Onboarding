# CI notes

Author: Mehzabeen Malik

Plain commands any CI system can run, from the repository root. No CI-vendor
configuration is included on purpose.

## Install

```bash
pnpm install --frozen-lockfile
pnpm winit
```

## Lint and format

```bash
pnpm lint
pnpm lint:python
npx prettier --check .
ruff format --check apps/bff-customer apps/bff-internal packages/python
```

## Typecheck

```bash
pnpm typecheck
```

## Test

```bash
pnpm test                       # unit tests of every project (tests/)
pnpm test:int                   # integration tests (itests/): needs the CI databases
(cd apps/bff-customer && poetry run pytest tests -q)   # evals are excluded by marker
(cd apps/bff-internal && poetry run pytest tests -q)
(cd packages/python/auth-core && ../../../apps/bff-customer/.venv/bin/pytest -q)
(cd scripts/codegen && npx tsx generate-ts-contracts.ts)
```

The sign-in tests need no Okta tenant and no network: they use the in-process mock
gateway with test-only values defined in the tests themselves.

## Build

```bash
pnpm build
```
