---
name: add-logging
description: Add or review application logging for a new or changed feature, route, service or integration, following ADR-0005. Use whenever you create or modify a FastAPI route, service under services/, outbound call (DB, email, Claude API, httpx), background job or state transition, or when asked to add logging, error handling or events.
tags:
  - logging
  - observability
  - adr-0005
---

# Add logging (ADR-0005)

Standard: `knowledge/architecture-decisions/0005-application-logging.md`. Shared code: `packages/python/mckesson-onboard-logging` (`mckesson_logging`).
Do this as part of the feature, not as a follow-up. Don't wait to be asked.

## Checklist

1. **Logger**: `from mckesson_logging import get_logger` (or `app.logging` in bff-customer), `log = get_logger(__name__)` at module level. Never `print`, `logging.getLogger`, or a new logging setup.
2. **New service or BFF**: `configure_logging()` at import, `app.add_middleware(CorrelationMiddleware)` (add it before CORS so CORS stays outermost), then `init_telemetry(app)` last, set `SERVICE_NAME`, add `expose_headers=["X-Request-ID"]` if it serves browsers. Copy the setup in `apps/mckesson-onboard-bff-internal/src/app/main.py`.
3. **Events**: `log.info("noun_verb_past", key=value)`. `snake_case`, context in fields, never interpolated into the event string.
4. **Levels**:
   - `INFO`: request lifecycle and business events and state transitions (`onboarding_submitted`).
   - `WARNING`: recoverable or degraded (`claude_api_retry`, fallback used, validation rejected).
   - `ERROR`: failure needing attention, with `log.exception(...)` or `exc_info=True` inside `except`.
   - `DEBUG`: diagnostics only; disabled when deployed.
5. **Where to log** (add logging to each that applies):
   - State changes and decisions: one `INFO` after success, with ids (`customer_id`, `session_id`), not payloads.
   - Every outbound call (DB, email, Claude, other service): `duration_ms`, outcome, `WARNING`/`ERROR` on failure. Never the request body.
   - Every `except` that handles an error: log it (`WARNING`/`ERROR`) or re-raise. No silent `except: pass`.
   - Do not log per-request lifecycle yourself; `CorrelationMiddleware` does it.
6. **Unhandled errors**: don't catch `Exception` just to return a 500. Let it reach the middleware, which logs `unhandled_exception` and returns the standard envelope with a reference. Raise `HTTPException` for expected failures. Plain-language messages only, no exception text.
7. **Never log** credentials, tokens, API keys, request/response bodies, or PII/PHI (names, emails, phone, addresses, DEA/NPI/license numbers). Log identifiers. Masking in `mckesson_logging.masking` is a safety net, not permission. The logged user field is `idp_user_id` (Okta `uid`, else `sub`; never an email); internal `user_id` (iam.user uuid) only once resolved from the database.
8. **Tests**: assert the event is emitted for the new path (and the log line has no PII). See `apps/mckesson-onboard-bff-customer/tests/test_logging_standard.py` for the buffer fixture.
9. **Frontend** (`apps/web-*`): UI logging is not implemented (deferred, ADR-0005 Phase 2). Do not add a frontend logger, `console.*` logging or error-reference UI unless asked.

## Example

```python
log = get_logger(__name__)

async def submit(session_id: str, customer_id: str) -> None:
    started = time.monotonic()
    try:
        await email.send_confirmation(customer_id)
    except EmailError:
        log.warning("confirmation_email_failed", customer_id=customer_id, session_id=session_id, exc_info=True)
    log.info("onboarding_submitted", customer_id=customer_id, session_id=session_id,
             duration_ms=round((time.monotonic() - started) * 1000, 2))
```
