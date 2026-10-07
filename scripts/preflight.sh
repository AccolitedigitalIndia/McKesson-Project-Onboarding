#!/usr/bin/env bash
# Preflight — run before pushing to reduce surprise pipeline failures.
# Mirrors the key checks in bitbucket-pipelines.yml.

set -e

cd "$(dirname "$0")/.."

echo "==> pnpm turbo run lint typecheck"
pnpm turbo run lint typecheck

echo "==> pnpm lint:python (ruff)"
pnpm lint:python

echo "==> mypy apps/bff-customer"
(cd apps/bff-customer && poetry run mypy src --ignore-missing-imports --explicit-package-bases)

echo "==> mypy packages/python/schemas"
(cd packages/python/schemas && poetry run mypy src --ignore-missing-imports --explicit-package-bases)

echo "==> pnpm turbo run build"
pnpm turbo run build

echo "==> pnpm turbo run test"
pnpm turbo run test

echo "==> pre-commit run --all-files"
# SKIP=: these hooks already ran explicitly above; avoid double-execution.
SKIP=tsc-check,mypy-per-package pre-commit run --all-files

echo ""
echo "All preflight checks passed."
