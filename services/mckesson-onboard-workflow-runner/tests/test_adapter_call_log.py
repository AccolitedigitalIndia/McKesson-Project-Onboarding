"""The levels and outcomes of the adapter sender's failure lines (MPL-1183).

``adapter_call_failed`` and ``adapter_call_timed_out`` are written after the mapped executor error
is built: a failure the outbox will retry is a WARNING (``retry``), one it gives up on at once is
an ERROR (``failure``). No database: the session, the operation and the directory are fakes.
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from integration_core import (
    AuthError,
    IntegrationError,
    OutcomeUnknownError,
    PermanentError,
    RetryableError,
    UnexpectedResponseError,
)
from structlog.testing import capture_logs

from app.adapters.base import VendorUnavailable
from app.config_client import OperationPolicy
from app.executor.base import OutboxItem, PermanentFailure, SendContext, VendorFailure
from app.executor.senders import adapter as adapter_module
from app.executor.senders.adapter import CallAdapterPayload, CallAdapterSender
from app.identity import TenantInfo

TENANT = uuid.uuid4()
CASE = uuid.uuid4()


class _Operation:
    key = "hibcc.lookup"
    response_event = None
    timed = False  # a lookup that is retried in place keeps its own tests (test_lookup_flow)

    def __init__(self, call: Any) -> None:
        self._call = call

    async def call(self, _ctx: Any) -> Any:
        return await self._call()


class _Directory:
    async def tenants(self, uids: list[uuid.UUID]) -> dict[uuid.UUID, TenantInfo]:
        return {uid: TenantInfo(uid=uid, code="PATEL", name="Patel") for uid in uids}


def _context(operation: _Operation) -> SendContext:
    item = OutboxItem(
        uid=uuid.uuid4(),
        tenant_uid=TENANT,
        onboarding_case_uid=CASE,
        workflow_step_instance_uid=None,
        action_type="call_adapter",
        payload={},
        retry_count=2,
        idempotency_key="key-1",
    )
    adapters = SimpleNamespace(
        create=lambda _key, _inputs: operation, manual=False, is_live=lambda _key: True
    )
    return SendContext(
        session=None,  # type: ignore[arg-type]
        item=item,
        services=SimpleNamespace(adapters=adapters),  # type: ignore[arg-type]
    )


async def _send(
    monkeypatch: pytest.MonkeyPatch, call: Any, *, idempotent: bool, timeout: float | None = None
) -> tuple[BaseException, dict[str, Any]]:
    async def load_policy(_key: str) -> OperationPolicy:
        return OperationPolicy(idempotent=idempotent, timeout_seconds=timeout)

    monkeypatch.setattr(adapter_module, "load_policy", load_policy)
    monkeypatch.setattr(adapter_module, "current_identity", lambda: _Directory())
    sender = CallAdapterSender(CallAdapterPayload(operation="hibcc.lookup"))
    with capture_logs() as logs, pytest.raises(Exception) as raised:  # noqa: PT011
        await sender.send(_context(_Operation(call)))
    [line] = [e for e in logs if e["event"].startswith("adapter_call_")]
    return raised.value, line


def _raises(exc: IntegrationError) -> Any:
    async def call() -> None:
        raise exc

    return call


async def _hangs() -> None:
    await asyncio.sleep(5)


def _pinned(line: dict[str, Any], level: str, outcome: str) -> None:
    assert (line["log_level"], line["outcome"]) == (level, outcome)
    assert line["category"] == "integration"
    assert line["target_system"] == "hibcc"
    assert line["retry_count"] == 2


@pytest.mark.parametrize("idempotent", [True, False])
async def test_a_transient_error_is_a_retry_warning_whatever_the_operation(
    monkeypatch: pytest.MonkeyPatch, idempotent: bool
) -> None:
    error, line = await _send(
        monkeypatch, _raises(RetryableError("x", code="http_503")), idempotent=idempotent
    )
    assert type(error) is VendorUnavailable
    assert line["event"] == "adapter_call_failed"
    _pinned(line, "warning", "retry")


@pytest.mark.parametrize("cls", [PermanentError, AuthError, UnexpectedResponseError])
async def test_a_refusal_is_a_failure_error(
    monkeypatch: pytest.MonkeyPatch, cls: type[IntegrationError]
) -> None:
    error, line = await _send(monkeypatch, _raises(cls("x", code="refused")), idempotent=True)
    assert type(error) is VendorFailure and isinstance(error, PermanentFailure)
    assert line["event"] == "adapter_call_failed"
    _pinned(line, "error", "failure")


@pytest.mark.parametrize(
    ("idempotent", "error_type", "level", "outcome"),
    [
        (True, VendorUnavailable, "warning", "retry"),
        (False, VendorFailure, "error", "failure"),
    ],
)
async def test_a_lost_answer_follows_the_idempotency_of_the_operation(
    monkeypatch: pytest.MonkeyPatch,
    idempotent: bool,
    error_type: type[Exception],
    level: str,
    outcome: str,
) -> None:
    error, line = await _send(
        monkeypatch, _raises(OutcomeUnknownError("x", code="http_503")), idempotent=idempotent
    )
    assert type(error) is error_type
    assert line["event"] == "adapter_call_failed"
    _pinned(line, level, outcome)


@pytest.mark.parametrize(
    ("idempotent", "error_type", "level", "outcome"),
    [
        (True, VendorUnavailable, "warning", "retry"),
        (False, VendorFailure, "error", "failure"),
    ],
)
async def test_a_timeout_follows_the_idempotency_of_the_operation(
    monkeypatch: pytest.MonkeyPatch,
    idempotent: bool,
    error_type: type[Exception],
    level: str,
    outcome: str,
) -> None:
    error, line = await _send(monkeypatch, _hangs, idempotent=idempotent, timeout=0.01)
    assert type(error) is error_type
    assert line["event"] == "adapter_call_timed_out"
    _pinned(line, level, outcome)
