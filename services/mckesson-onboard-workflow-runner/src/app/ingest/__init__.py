"""The ingest process: Kafka messages in, canonical events out.

Salesforce calls MuleSoft, MuleSoft publishes to Kafka, and this process reads the topic, turns
each message into the canonical envelope (``app.schemas.EventIn``) and posts it to the runner's
``POST /events`` with the ``event-source`` key. It is a separate process from the same image
(``python -m app.ingest``): it has no database and decides nothing about the workflow.

Kafka itself (connection, consuming, commit, dead letters, replay) is the shared package
``mckesson_kafka``; any service that needs Kafka uses that. What is here is only what is this
process's own: ``contract`` (the message MuleSoft sends), ``mapper`` (message to envelope),
``forwarder`` (the HTTP call and how its answer is read), ``processor`` (one message: map, forward,
retry or dead-letter, commit), ``health`` (liveness for a process with no API), ``settings`` and
``replay`` (a command).
"""
