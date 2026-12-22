# Lessons learned: things that broke before, as a review checklist

Hand-written. Each item is something that actually failed in this repo (the PR or deploy it came from is named). A reviewer
(the `sree_reviews` skill, checks A, C, G, I, J) checks every change against the matching items. Add an item when something
breaks that a review could have caught; keep each to what to look for.

## Code and framework traps

- **`@audited` handler that takes its own `Request`** (PR 159): FastAPI injects one `Request` per route; the decorator's own
  parameter replaced the handler's, so `approve_task()` failed with "missing 1 required positional argument: 'request'" (a 500 on
  `POST /tasks/{id}/approve`). Look for: a decorator that adds a parameter of a type FastAPI injects once (`Request`,
  `BackgroundTasks`, `Response`), and a handler that also declares it.
- **`from __future__ import annotations` plus a local import in a test**: `typing.get_type_hints` resolves strings in the module's
  globals, so a name imported inside a test function raises `NameError` (PR 159). Import it at module level.
- **Mixing a new test with an old helper's types**: mypy's `no-untyped-call` fails a typed test calling an untyped helper
  (`test_vis_0001.py`). Type the helper.

## Database and migrations

- **Two Alembic heads after merging `dev`** (PR 156): a migration whose `down_revision` was the old head forks the chain once `dev`
  adds its own. Before merging or opening a PR, list heads (`down_revision` that nobody revises) and re-parent an unreleased migration.
- **A migration must not name the application package**: `test_migrations_are_frozen_snapshots_that_never_import_the_models` fails on
  the text `mckesson_db` anywhere in a migration file, including a docstring.
- **A test that counts users or rows after a full upgrade** breaks when a later migration seeds more: `test_upgrading_in_dev_creates_nobody`
  excludes the users of `PWLOGIN_0004`; a new seeding migration (`ASSIGN_0001`) must be added to the exclusion.
- **A revision that other branches revise** needs the test of its `down_revision` updated (`test_vis_0001` asserted the old parent).

## Capacity and runtime

- **Database connection slots** (dev deploy, run 51002798194): dev and QA Postgres are B1ms (50 connections, 10 reserved). Every
  service held 5 idle connections (default pool 5), 39 of 40 were used while idle, and the `db-migrate` pod failed with
  `TooManyConnectionsError`. A new service, a bigger pool, a new worker or a new scheduled job needs its connection budget checked
  against the environment's server. dev now sets `DB_POOL_SIZE=2` for five services; QA does not.
- **A deploy check that reads only the tail of a log** (PR 161): `releases.sh temporal-check` read the last 1000 lines and missed a
  line written two seconds after start-up. A check that greps a log needs the whole log or `--since`.

## Deploy and configuration

- **A secret the pod mounts must exist before the pod starts** (dev run 50980777169): `CreateContainerConfigError` "secret
  `workflow-runner-env` not found". The Helm upgrade can apply the Deployment before the `SecretProviderClass`. New `secrets:` entries
  need their vault secret created first (now automated for case-service: `infra/devops/jobs/case-service-secrets.yaml`).
- **A required env value that is missing fails at start-up**: the runner refuses to start with `WORKER_TEST_UI: "true"` (renamed
  `WORKER_CONSOLE_API`); a merge reintroduced the old name. Renamed settings need a grep of every values file and every env.
- **Dev has a value QA does not** (`env-parity.md`): a dev-only key that the code needs in QA (for example the inactive-user job
  settings) is a deploy gap for the next QA promotion.
- **Hand changes in Azure** must be mirrored in `infra/terraform` (identities, role assignments, state); a user-assigned identity in
  the wrong region is replaced, not updated.
- **The vault firewall admits the cluster, not a developer machine or a GitHub runner**: automation that writes to Key Vault runs
  in the cluster (a Job with the `secrets-writer` identity).

## Workflow and process

- **A PR merged before its last fix was pushed** (PR 159 / 160): the fix commit missed the merge and had to ride on another PR.
  Check that the PR head is the commit you expect before merging.
- **A promotion branch to `qa-release`** must be merged with a merge commit (not squash); conflicts are resolved on a branch that
  has `dev`'s content and `qa-release` merged in, never by force-pushing.
- **Privileged Azure role assignments** (Owner, User Access Administrator) cannot be removed by an Owner activated through PIM here
  (an ABAC condition on that role): removing someone's Owner access needs a subscription-level administrator.
