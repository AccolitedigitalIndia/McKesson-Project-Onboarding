# The Kafka ingest on dev

`python -m app.ingest` (in `services/mckesson-onboard-workflow-runner`, the runner's own image) reads the topic
MuleSoft publishes Salesforce events to, turns each message into the canonical event and posts it to the runner's
`POST /events`. Kafka itself (connection, TLS and SASL, commit, dead letters, replay) is the shared package
`packages/python/mckesson-onboard-kafka`: another service that needs Kafka uses the same one.

```
Salesforce -> MuleSoft -> Kafka topic -> workflow-ingest -> POST /events -> workflow-runner -> database
                                            \-> <topic>.dead-letter   (a message that can never be accepted)
```

It is a Helm service of the `onboarding-workflow` release (`workflow-ingest` in `values/values-workflow-dev.yaml`),
**disabled** until the things below exist: it needs a Kafka cluster that nothing in this repository provides.

## What has to exist before `enabled: true`

| What | Who | Notes |
| --- | --- | --- |
| A Kafka cluster reachable from the cluster, over TLS | Kafka platform team | Set `KAFKA_BOOTSTRAP_SERVERS`. A private CA: mount it and set `KAFKA_SSL_CAFILE`. Mutual TLS: `KAFKA_SSL_CERTFILE` + `KAFKA_SSL_KEYFILE` |
| The source topic and the dead-letter topic | Kafka platform team | Dead-letter topic: **retention 7 days** (`retention.ms=604800000`). One partition per opportunity-key lane is enough to start; MuleSoft must key messages by opportunity so one opportunity's events stay in order |
| ACLs | Kafka platform team | **The ingest identity** (`dev-kafka-ingest-*`): READ on the source topic and its consumer group `workflow-runner-ingest`, WRITE on the dead-letter topic. Nothing else: it cannot read dead letters or write the source topic. **The replay identity** (a second SASL user, `dev-kafka-replay-*`, held by the on-call group, not by the pod): DESCRIBE and READ on the dead-letter topic, WRITE on the source topic. **The dead-letter topic holds the same data as the source topic** (names, emails, addresses), unredacted, because a replay needs it: only the ingest writes it, only the replay identity reads it |
| A SASL user for the ingest, and one for replay | Kafka platform team | The ingest's: Key Vault secrets `dev-kafka-ingest-username` and `dev-kafka-ingest-password` (the pod). The replay user's are **not** mounted in the pod (see Replay) |
| `id-workflow-ingest-dev` identity with Key Vault read access | Contributor + an admin | Same steps as `id-workflow-runner-dev` in `workflow-runner-dev.md`; put its client id in the values |
| The event definitions the ingest sends (`salesforce.opportunity.secure_voc` and the customer types) are seeded in the runner's database | You | The workflow release has been applied (`APPLY_WORKFLOW_RELEASES`). Before that the runner answers 422 `unknown_event_type` and **every message is dead-lettered**; replay them once it is seeded (see below) |
| Alert rules exist on the events listed under "Alert on these log events" | Platform / on-call | **Not built yet** (health-check alerting, AC4). A 5xx, a 401 or a wrong URL is retried without limit and blocks the whole partition: until alerts exist, an ERROR log line is the only signal |
| The runner's `event-source` key as its own secret | You | `dev-workflow-ingest-runner-token` = the value of the `event-source` entry of `dev-workflow-runner-tokens`. They must match or every call is a 401 and the ingest retries for ever (and logs `ingest_message_stuck`) |

**The chart guard.** `internal-services.yaml` now refuses to render any **enabled** internal service whose
`workloadIdentityClientId` is the zero identity or whose `config` has a value containing `TODO`. Not just this one:
every internal service goes through it. None of the enabled ones has such a value today (a `# TODO` comment does not
count), and a disabled service is not checked, which is why `workflow-ingest` can keep its placeholders until it is enabled.

## Run, check, replay

```powershell
kubectl -n bounteous-mack-onboard-dev logs deploy/workflow-ingest --tail=50
kubectl -n bounteous-mack-onboard-dev port-forward deploy/workflow-ingest 8008:8008   # /health and /ready
```

`/health` is the loop's heartbeat (a hung loop is restarted); `/ready` is true once the consumer has started. Both
fail if the loop has shown no sign of life for `INGEST_LIVENESS_SECONDS` (180; it must be more than `INGEST_REQUEST_TIMEOUT_SECONDS` + 5, or the process refuses to start).

**Alert on these log events** (all at ERROR): `ingest_message_dead_lettered` (a message was set aside: read its
`reason`), `ingest_message_stuck` (a message has been retried `INGEST_ESCALATE_EVERY` times: the runner is down or
the key is wrong), `ingest_commit_failed`, `ingest_dead_letter_failed`, `ingest_message_unprocessable`, `kafka_poll_failed` (with `giving_up=true`), `ingest_crashed`. A bad setting exits with code 2 and `ingest_configuration_invalid`: restarting will not help.

## Dead letters and replay

A message is dead-lettered (with the header `dead_letter_reason`) only when it can never be accepted as it is:

| `dead_letter_reason` | Meaning | Usual fix |
| --- | --- | --- |
| `invalid_message` | Not JSON, or not the wrapper (`type`, `schema_version`, `data`; `id` is optional and ignored) | The sender (MuleSoft) |
| `processing_error` | The message broke the reader itself (for example JSON nested far too deep) | Look at the `ingest_message_unprocessable` log line (`error_type`); a bug if it is a mapper |
| `unsupported_type` | An event type step 1 does not map | Add the mapping, then replay |
| `invalid_data` | `data` does not match the contract (`ingest_message_unmappable` names the fields) | The sender, or the contract |
| `runner_<status>[_<code>]` | The runner refused the event for good (400, 413 or 422) | The event definition or the payload |
| `retries_exhausted_<code>` | The runner answered 409 or "onboarding not found" `INGEST_MAX_CONFLICT_ATTEMPTS` times | The workflow or onboarding the event waits for |

Everything else (a wrong key, a runner that is down, a wrong URL) is retried for ever and **never** dead-lettered.

After fixing the cause, replay with the **replay identity**, from a machine of the on-call group, not from the pod
(the pod's identity cannot read the dead-letter topic, by design). Counts only without `--yes`; the runner's
`dedupe_key` stops a message that was already handled from being handled twice (for E01 it is the opportunity: one onboarding starts for an opportunity, so a second message for the same one is the same event, whatever its id **or content**: a *corrected* message for the same opportunity is dropped, with `event_duplicate_ignored` in the runner's log as the only trace. Send a correction straight to the runner's `POST /events` with a new key):

```powershell
cd services/mckesson-onboard-workflow-runner
$env:PYTHONPATH = "src"
# KAFKA_BOOTSTRAP_SERVERS, KAFKA_SECURITY_PROTOCOL, KAFKA_SASL_* (the replay user), INGEST_TOPIC, INGEST_DEAD_LETTER_TOPIC
poetry run python -m app.ingest.replay
poetry run python -m app.ingest.replay --reason unsupported_type --yes
```

A replay reads the dead-letter topic from its start up to where it ends when it begins, and writes each message back
to the source topic with a `replayed_from` header. Running it twice writes everything twice (the runner ignores the
second copy): use `--reason` and `--limit` to replay a part.

## Locally

`docker compose -f infra/docker/docker-compose.kafka.yml up -d` starts one Kafka with the topics. See the
runner `README.md` ("The ingest process") for the variables and `scripts/dev_mulesoft.py`, a stand-in for MuleSoft.
