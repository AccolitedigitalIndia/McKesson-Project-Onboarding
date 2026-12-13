# services/

Internal-only backends that sit **behind** a BFF (`apps/mckesson-onboard-bff-customer`, `apps/mckesson-onboard-bff-internal`) — e.g. a future `auth-service`, `notification-service`, `user-service`, `billing-service`. Nothing here is called directly by a browser; a BFF would reach it over internal HTTP/gRPC.

`example-service/` is the **blueprint** for these services: a working FastAPI + PostgreSQL (SQLAlchemy 2.x async) + Alembic service with a DB-aware `/health`, a sample CRUD resource, a Python 3.11 Docker image, a docker-compose stack and real-Postgres integration tests. It is linted, type-checked and tested in CI (`bitbucket-pipelines.yml`) but not deployed. To start a new service, follow "Create a new service from this blueprint" in [`example-service/README.md`](example-service/README.md).
See `user-service/` and `invitation-service/` for the current layout.
