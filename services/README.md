# services/

Internal-only backends that sit **behind** a BFF (`apps/mckesson-onboard-bff-customer`, `apps/mckesson-onboard-bff-internal`) — e.g. a future `auth-service`, `notification-service`, `user-service`, `billing-service`. Nothing here is called directly by a browser; a BFF would reach it over internal HTTP/gRPC.

`example-service/` is the **blueprint** for these services: a working FastAPI + PostgreSQL (SQLAlchemy 2.x async) + Alembic service with a DB-aware `/health`, a sample CRUD resource, a Python 3.11 Docker image, a docker-compose stack and real-Postgres integration tests. It is linted, type-checked and tested in CI (`bitbucket-pipelines.yml`) but not deployed. To start a new service, follow "Create a new service from this blueprint" in [`example-service/README.md`](example-service/README.md).
See `user-service/` and `invitation-service/` for the current layout.

## Ports and schema owners (local)

| Service | Port | Owns |
| --- | --- | --- |
| `mckesson-onboard-user-service` | 8003 | schema `onboard` (tenants, users, roles, permissions) |
| `mckesson-onboard-workflow-runner` | 8004 | schema `runtime` (cases, events, tasks, outbox); its console APIs serve WFC |
| `mckesson-onboard-mcp` | 8005 | none (calls the rule service) |
| `mckesson-onboard-rules` | 8006 | rules (`config.rule`, `config.rule_version`) |
| `mckesson-onboard-invitation-service` | 8007 | none |
| `mckesson-onboard-configurator-service` | 8010 | schema `config` (workflow definitions and catalogues), except the rules |

The workflow runner touches only `runtime`: identity comes from the user-service and the workflow definition from the
configurator-service. The configurator-service reads two tables of the rules service's part of `config` (`config.rule`
and `config.rule_version`) to resolve the rules a workflow version uses. No service has a database role of its own yet
(they share one `DATABASE_URL`), so the runner's runtime-only boundary is enforced by guard tests
(`tests/test_no_onboard_access.py`, `tests/test_no_config_access.py`) until separate roles exist.
