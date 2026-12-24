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

1. **Logger**: `from mckesson_logging import get_logger, log_context, timed_call` (or `app.logging` in bff-customer), `log = get_logger(__name__)` at module level. Never `print`, `logging.getLogger`, or a new logging setup.
2. **New service or BFF**: `configure_logging()` at import, `app.add_middleware(CorrelationMiddleware)` (add it before CORS so CORS stays outermost), then `init_telemetry(app)` last, set `SERVICE_NAME`, add `expose_headers=["X-Request-ID"]` if it serves browsers. Copy the setup in `apps/mckesson-onboard-bff-internal/src/app/main.py`.
3. **Events**: `log.info("noun_verb_past", key=value)`. `snake_case`, context in fields, never interpolated into the event string.
4. **Levels**: one question picks between `WARNING` and `ERROR`: *can processing carry on?* Yes: `WARNING`. No: `ERROR`.
   - `INFO`: request lifecycle, business events, state transitions, completed calls, and refused requests (`access_denied`).
   - `WARNING`: failed or degraded but processing continues (a call failed and will be retried, a fallback was used, an input was rejected).
   - `ERROR`: an operation failed and cannot go further, with `log.exception(...)` or `exc_info=True` inside `except`.
   - A retried call is `WARNING` + `outcome="retry"` each time and one `ERROR` + `outcome="failure"` when the retries run out.
   - `DEBUG`: diagnostics only; disabled when deployed.
5. **Log contract** (ADR-0005, MPL-1183): the top level of a line is a fixed envelope (`event`, `category`, `outcome`, `onboarding_id`, `tenant_id`, `duration_ms`, `retry_count`, `target_system`, ...). Pass `category=` (`request`, `security`, `business`, `domain_event`, `integration`, `data`, `job`, `system`) and `outcome=` (`success`, `failure`, `denied`, `rejected`, `retry`, `skipped`) on every line you add. Any other field you pass is written under `attributes`: free to add, but keep a key's type stable, namespace it, and put no bodies or PII in it. Do not reuse `outcome` or `category` for your own words (put them in a field such as `result`). Use `onboarding_id` for the case, never a new name.
   - Outside an HTTP request (a job, a scheduled event, an outbox row) bind the case with `with log_context(onboarding_id=..., tenant_id=...):`.
   - An outbound call: `with timed_call(log, "event_name", target_system="okta", retry_count=n, will_retry=...) as extra:` writes the outcome, `duration_ms` and `retry_count` at the right level and re-raises.
   - An event the system receives or sends must be on `config.event_definition`; add a definition with a new Alembic revision, or `test_event_list.py` fails.
6. **Where to log** (add logging to each that applies):
   - State changes and decisions: one `INFO` after success, with ids (`tenant_id`, `session_id`), not payloads.
   - Every outbound call (DB, email, Claude, other service): `timed_call`, or set the same fields by hand (`category="integration"`, `outcome`, `duration_ms`, `retry_count`, `target_system`); `WARNING` + `outcome="retry"` when it will be retried, `ERROR` + `outcome="failure"` when it cannot go on. Never the request body.
   - Every `except` that handles an error: log it (`WARNING`/`ERROR`) or re-raise. No silent `except: pass`.
   - Do not log per-request lifecycle yourself; `CorrelationMiddleware` does it.
7. **Unhandled errors**: don't catch `Exception` just to return a 500. Let it reach the middleware, which logs `unhandled_exception` and returns the standard envelope with a reference. Raise `HTTPException` for expected failures. Plain-language messages only, no exception text.
8. **Never log** credentials, tokens, API keys, request/response bodies, or PII/PHI (names, emails, phone, addresses, DEA/NPI/license numbers). Log identifiers. Masking in `mckesson_logging.masking` is a safety net, not permission. The logged user field is `idp_user_id` (Okta `uid`, else `sub`; never an email); internal `user_id` (iam.user uuid) only once resolved from the database.
9. **Tests**: assert the event is emitted for the new path (and the log line has no PII). See `apps/mckesson-onboard-bff-customer/tests/test_logging_standard.py` for the buffer fixture.
10. **Frontend** (`apps/web-*`): UI logging is not implemented (deferred, ADR-0005 Phase 2). Do not add a frontend logger, `console.*` logging or error-reference UI unless asked.

11. **Fresh-eyes check** (after the code and tests are written, backend changes only): start the `python-reviewer` subagent on the files you changed, told to check **only the Logging (ADR-0005) section** of its list and the "Never log" rule, and to report, not edit. It has not seen your reasoning, so it catches a missed `except`, an interpolated event name or a PII field that the author reads past. Fix what it confirms, and re-read each cited line yourself before acting on it. Skip this step for a one-line logging tweak.

## Example

```python
log = get_logger(__name__)

async def submit(session_id: str, tenant_id: str) -> None:
    started = time.monotonic()
    try:
        await email.send_confirmation(tenant_id)
    except EmailError:
        log.warning("confirmation_email_failed", tenant_id=tenant_id, session_id=session_id, exc_info=True)
    log.info("onboarding_submitted", tenant_id=tenant_id, session_id=session_id,
             duration_ms=round((time.monotonic() - started) * 1000, 2))
```
