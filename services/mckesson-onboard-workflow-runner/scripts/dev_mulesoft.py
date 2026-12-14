"""A local stand-in for MuleSoft, for development only.

The real MuleSoft flow does not exist yet (it needs the integration team and an approval). This is
the smallest thing that behaves like it for the ingest process: an HTTP API that Salesforce (or
you, with curl) calls, which wraps the payload in the message contract (``app/ingest/contract.py``)
and publishes it to Kafka with the shared publisher. It decides nothing about the workflow and
talks to no database.

It publishes whatever it is sent, with no sign-in, so it refuses to start unless
``ENVIRONMENT=local`` (which also keeps ``mckesson_kafka`` from accepting clear text elsewhere).

    ENVIRONMENT=local KAFKA_BOOTSTRAP_SERVERS=localhost:9092 INGEST_TOPIC=salesforce.opportunity \\
      poetry run python scripts/dev_mulesoft.py        # http://127.0.0.1:8081

    POST /api/salesforce/opportunities/secure-voc          # E01: opportunity moved to Secure VOC
    POST /api/messages                                     # any wrapper as it is (a bad message)
    GET  /health

The body of the first is the ``data`` of the contract (``SecureVocData``). ``event_id`` (a query
parameter) is the message id: the same id twice is one event (try the duplicate case). Messages are
keyed by opportunity, so all the events of one opportunity go to one partition, in order: the
real MuleSoft flow must do the same.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

for _src in (
    Path(__file__).resolve().parents[1] / "src",
    Path(__file__).resolve().parents[3]
    / "packages"
    / "python"
    / "mckesson-onboard-logging"
    / "src",
):
    sys.path.insert(0, str(_src))

import uvicorn  # noqa: E402
from fastapi import FastAPI, Query  # noqa: E402
from mckesson_kafka import KafkaPublisher, KafkaSettings  # noqa: E402

from app.ingest.contract import SecureVocData  # noqa: E402

PORT = int(os.environ.get("MULESOFT_STUB_PORT", "8081"))
TOPIC = os.environ.get("INGEST_TOPIC", "salesforce.opportunity")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if os.environ.get("ENVIRONMENT", "").strip().lower() != "local":
        raise RuntimeError("the MuleSoft stand-in has no sign-in: only with ENVIRONMENT=local")
    app.state.publisher = KafkaPublisher(KafkaSettings.from_env())
    await app.state.publisher.start()
    try:
        yield
    finally:
        await app.state.publisher.stop()


app = FastAPI(title="MuleSoft stand-in (local development only)", lifespan=lifespan)


async def publish(message: dict[str, Any], key: str) -> dict[str, Any]:
    partition, offset = await app.state.publisher.publish(
        TOPIC, json.dumps(message).encode(), key=key.encode()
    )
    return {
        "message_id": message.get("id"),
        "topic": TOPIC,
        "partition": partition,
        "offset": offset,
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "topic": TOPIC}


@app.post("/api/salesforce/opportunities/secure-voc", status_code=202)
async def secure_voc(
    body: SecureVocData, event_id: str | None = Query(default=None, max_length=150)
) -> dict[str, Any]:
    message = {
        "id": event_id or f"sf-{uuid.uuid4()}",
        "type": "salesforce.opportunity.secure_voc",
        "schema_version": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
        "data": body.model_dump(exclude_none=True),
    }
    return await publish(message, key=body.opportunity_id)


@app.post("/api/messages", status_code=202)
async def raw_message(body: dict[str, Any]) -> dict[str, Any]:
    data = body.get("data")
    key = str(data.get("opportunity_id")) if isinstance(data, dict) else str(body.get("id", ""))
    return await publish(body, key=key)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")
