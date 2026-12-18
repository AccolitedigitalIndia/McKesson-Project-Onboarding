# Step 1 local demo (MuleSoft -> Kafka -> ingest -> runner -> Temporal)

Local-only tooling. Every key and password here is a throwaway value for a developer's machine.

- `oauth_stub.py <port> <cert_dir>`: https stand-in for the identity provider (client-credentials token, JWKS). Client `ingest-demo`.
- `drive.py`: helpers to send a MuleSoft message (`send`, `base`), read tasks and answer them (`answer`) and query the database (`sql`).
- `grant_demo_permissions.sql`: gives the demo staff groups the task-answer permissions and a membership in the "Provider Solutions"
  tenant (the seeded matrix grants none yet, and case owners are checked in that tenant).

Needs: Postgres, Temporal, Kafka, user-service, case-service, the runner (`WORKER_ENGINE=temporal`, `WORKER_TEST_UI=true`,
`NPI_MODE=live`, `EVENT_SOURCE_OIDC_*` pointing at the stub, `SSL_CERT_FILE` = system CAs + the stub cert), `dev_mulesoft.py`
and the ingest process. A fresh database must be migrated with `APPLY_WORKFLOW_RELEASES=true` and an approver user.
