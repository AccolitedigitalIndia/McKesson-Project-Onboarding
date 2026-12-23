# mckesson-onboard-kafka (`mckesson_kafka`)

Kafka for the McKesson backends, the same in every service. A service that needs Kafka depends on
this package and writes only what is its own: what a message means.

| | |
|---|---|
| `KafkaSettings` | the connection from the environment (`KAFKA_*`, or another prefix for a second cluster): brokers, TLS (private CA, mutual TLS), SASL (`PLAIN`, `SCRAM-SHA-256/512`). Refuses clear text (`PLAINTEXT`, `SASL_PLAINTEXT`) unless `ENVIRONMENT=local` |
| `MessageSource`, `KafkaSource` | read a topic, commit an offset only when told (offset + 1), stay in the consumer group while a message is retried (`idle`), stop on request, dead-letter a message that can never be processed |
| `KafkaPublisher` | an idempotent producer (`acks=all`), for outbound events and dead letters |
| `replay` | copy dead letters back to a topic, on purpose (dry run by default) |

```python
settings = KafkaSettings.from_env()  # KAFKA_BOOTSTRAP_SERVERS, KAFKA_SECURITY_PROTOCOL, ...
source = KafkaSource(settings, topic="t", group_id="g", dead_letter_topic="t.dead-letter")
await source.start()
async for message in source.messages():  # RawMessage, or None when a poll was empty
    ...  # process it, then:
    await source.commit(message)  # or: dead_letter(message, "reason_code") then commit
```

| Variable (prefix `KAFKA_`) | |
|---|---|
| `BOOTSTRAP_SERVERS` | required |
| `SECURITY_PROTOCOL` | `PLAINTEXT` (local only), `SSL`, `SASL_PLAINTEXT` (local only), `SASL_SSL` |
| `SASL_MECHANISM`, `SASL_USERNAME`, `SASL_PASSWORD` | required with a SASL protocol |
| `SSL_CAFILE` | a private CA. `SSL_CERTFILE` + `SSL_KEYFILE`: mutual TLS |

Behaviour a caller can rely on:

- **A broker that is briefly away is waited for.** A failed poll is logged (`kafka_poll_failed`, WARNING) and
  retried with a growing delay; after `max_poll_failures` (5) in a row `messages()` raises `SourceError("poll", ...)`
  (ERROR, `giving_up=true`) and the process is expected to exit and be restarted.
- **A rebalance during `idle` loses nothing.** The partitions are re-paused on every poll, and a record that is
  returned for a partition that arrived mid-wait is put back (`seek`), never dropped.
- **The reason code of a dead letter is the service's.** The package writes whatever short code it is given into the
  `dead_letter_reason` header, with the source topic, partition and offset; the codes of the runner's ingest are
  listed in `infra/devops/docs/workflow-ingest-dev.md`. Never put a value from the message in a reason.
- **`replay` ends** even when a partition never reaches its end offset (compaction, a transaction marker): after 15
  empty polls in a row it stops and logs `dead_letter_replay_ended_early`.
- **A consumer needs different access than a replay tool**: `replay` needs DESCRIBE and READ on the dead-letter topic
  and WRITE on the target topic; give it its own identity (see the ingest runbook).

Logging follows ADR-0005: ids and codes, never a message body.

```bash
poetry run pytest tests -q                                   # unit tests, no broker
KAFKA_TEST_BOOTSTRAP=localhost:9092 poetry run pytest itests -q   # against a real Kafka (CI: the "integration tests: kafka" job)
docker compose -f ../../../infra/docker/docker-compose.kafka.yml up -d   # one, for development
poetry run ruff check . && poetry run mypy src
```
