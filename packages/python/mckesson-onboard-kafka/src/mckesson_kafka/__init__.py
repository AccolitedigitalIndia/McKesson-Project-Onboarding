"""Kafka for the McKesson backends, the same in every service.

- ``KafkaSettings``: the connection (brokers, TLS, SASL) from the environment, checked at start-up.
- ``MessageSource`` and ``KafkaSource``: read a topic one message at a time, commit an offset only
  when asked, keep the consumer in its group while a message is being retried (``idle``), and move a
  message that can never be processed to a dead-letter topic.
- ``KafkaPublisher``: an idempotent producer (``acks=all``) for outbound events and dead letters.
- ``replay``: copy dead letters back to a topic, on purpose.

Nothing here knows what a message means: that is each service's own code. Logging follows ADR-0005
(ids and codes, never a message body). ``mckesson_logging`` is put on the path by the host app.
"""

from mckesson_kafka.errors import SourceError
from mckesson_kafka.publisher import KafkaPublisher
from mckesson_kafka.replay import ReplayResult, replay
from mckesson_kafka.settings import KafkaSettings
from mckesson_kafka.source import KafkaSource, MessageSource, RawMessage

__all__ = [
    "KafkaPublisher",
    "KafkaSettings",
    "KafkaSource",
    "MessageSource",
    "RawMessage",
    "ReplayResult",
    "SourceError",
    "replay",
]
