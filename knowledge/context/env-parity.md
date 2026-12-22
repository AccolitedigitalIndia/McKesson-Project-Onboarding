# Environment parity: dev against QA (Helm values)

Generated from `infra/devops/values/values*-dev.yaml` and `values*-qa.yaml` by `.claude/skills/sree_reviews/scripts/gen_context.py code`,
checked for drift in CI. Do not edit by hand. Read by the `sree_reviews` skill (check J). Names only, never values.
A key set in one environment and not the other is listed: it may be intended (a dev-only switch) or a forgotten value.
Keys that a service's chart default supplies are not in the values files and so not listed here.

| Service | Kind | Only in dev | Only in QA |
|---|---|---|---|
| bff-customer | config | `PASSKEY_REPLACEMENT_DISABLED` | `ACS_SENDER_ADDRESS`, `OKTA_ADMIN_CLIENT_ID`, `OKTA_ADMIN_DPOP_ENABLED`, `OKTA_ADMIN_KEY_ID`, `OKTA_ADMIN_ORG_URL` |
| bff-internal | config | `DB_POOL_SIZE` | - |
| case-service | config | `DB_POOL_SIZE` | - |
| configurator-service | config | `DB_POOL_SIZE` | - |
| invitation-service | config | - | `OKTA_ARCHIVE_BLOB_TIER`, `OKTA_ARCHIVE_MASK_PII` |
| user-service | config | `DB_POOL_SIZE` | - |
| workflow-ingest | config | `INGEST_DEAD_LETTER_TOPIC`, `INGEST_HEALTH_PORT`, `INGEST_RUNNER_OAUTH_CLIENT_ID`, `INGEST_RUNNER_OAUTH_TOKEN_URL`, `INGEST_TOPIC`, `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_SASL_MECHANISM`, `KAFKA_SECURITY_PROTOCOL`, `LOG_FORMAT`, `RUNNER_URL`, `SERVICE_NAME` | - |
| workflow-ingest | secrets | `INGEST_RUNNER_OAUTH_CLIENT_SECRET`, `KAFKA_SASL_PASSWORD`, `KAFKA_SASL_USERNAME` | - |
| workflow-runner | config | `DB_POOL_SIZE`, `INACTIVE_USERS_CRON`, `INACTIVE_USER_DAYS`, `INVITATION_AUTO_APPROVE`, `INVITATION_SERVICE_URL`, `SCHEDULED_JOBS_ENABLED` | - |
| workflow-runner | secrets | `INVITATION_SERVICE_API_KEY` | - |

Services with values in dev only: workflow-ingest. In QA only: none.
