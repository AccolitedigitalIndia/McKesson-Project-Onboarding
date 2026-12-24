"""Start-up checks that stop the app from booting into an unsafe configuration."""

from __future__ import annotations

import os

from app.auth import is_development_env
from app.document_storage import settings_problem, storage_backend, storage_settings
from app.logging import get_logger

log = get_logger(__name__)

# What the Okta lifecycle hook (MPL344-D1) needs to follow an account and to reset a reactivated
# person's factors. Without them an event is acknowledged to Okta but not recorded.
OKTA_LIFECYCLE_ENV = ("INVITATION_SERVICE_URL", "INVITATION_SERVICE_API_KEY", "USER_SERVICE_TOKEN")


def assert_customer_isolation_configured() -> None:
    """Refuse to start where customer isolation could not work (MPL-351 AC4).

    The per-customer checks in ``app.access`` need the database. Outside ``ENVIRONMENT=local``
    (an unset ENVIRONMENT counts as production) the app therefore needs ``DATABASE_URL``.
    """
    if is_development_env():
        return
    if not os.getenv("DATABASE_URL", "").strip():
        raise RuntimeError(
            "DATABASE_URL must be set outside ENVIRONMENT=local: without a "
            "database the customer isolation checks cannot run."
        )


# The only deployed environments that have no workflow runner yet (values-prod.yaml sets
# `environment: prod`). Everywhere else outside local the runner settings are required, so a name
# nobody listed (stage, uat, dev-2, a typo, or an unset ENVIRONMENT) fails closed.
RUNNERLESS_ENVIRONMENTS = ("prod", "production")


def assert_bounce_forwarding_configured() -> list[str]:
    """Check the runner settings a bounced invitation needs (AC6); return the ones that are missing.

    Without ``WORKFLOW_RUNNER_URL`` and ``WORKFLOW_RUNNER_TOKEN`` every bounce would be dropped
    with only a log line, and Okta never sends it again. Outside ENVIRONMENT=local that is a
    reason to refuse to start, for every environment except the named runner-less ones
    (``RUNNERLESS_ENVIRONMENTS``: production, which has no runner yet and whose customer sign-in
    must not stop for a bounce that cannot be forwarded). There an ERROR names the missing
    settings, and each dropped bounce is logged with its Okta event id (``bounce_not_forwarded``).
    An unset or unknown ENVIRONMENT is refused. The URL has no default, so it cannot point at
    localhost by mistake.
    """
    if is_development_env():
        return []
    missing = [
        name
        for name in ("WORKFLOW_RUNNER_URL", "WORKFLOW_RUNNER_TOKEN")
        if not os.getenv(name, "").strip()
    ]
    if not missing:
        return []
    environment = os.getenv("ENVIRONMENT", "").strip().lower()
    if environment not in RUNNERLESS_ENVIRONMENTS:
        raise RuntimeError(
            f"{missing[0]} must be set in {environment or 'an unset ENVIRONMENT'}: without it a "
            "bounced invitation cannot be passed to the workflow runner."
        )
    log.error("bounce_forwarding_not_configured", missing=missing, environment=environment)
    return missing


def assert_document_storage_configured() -> None:
    """Refuse to start with wrong document storage settings; log an ERROR when there are none.

    Outside ``ENVIRONMENT=local`` (an unset ENVIRONMENT counts as production) the backend must be
    ``azure`` (``DOCUMENT_STORAGE_BACKEND``, the default there), a set
    ``DOCUMENT_STORAGE_ACCOUNT_URL`` must be an https URL and a set ``DOCUMENT_STORAGE_BLOB_TIER``
    must be Hot, Cool or Cold. The container defaults to ``mckesson-customer-documents``.

    A missing account URL does not stop the app: an environment whose storage is not created yet
    must still serve everything else. An upload for a case is then a 503
    (``resolve_upload_target``), never accepted and lost.
    """
    if is_development_env():
        return
    if storage_backend() != "azure":
        raise RuntimeError(
            "DOCUMENT_STORAGE_BACKEND must be 'azure' outside ENVIRONMENT=local: an uploaded "
            "document must be kept."
        )
    settings = storage_settings()
    assert settings is not None  # noqa: S101 - the backend is azure
    if not settings.account_url:
        log.error("document_storage_not_configured", missing=["DOCUMENT_STORAGE_ACCOUNT_URL"])
        return
    problem = settings_problem(settings)
    if problem:
        raise RuntimeError(problem)


def assert_scanner_configured() -> None:
    """Refuse to start with a fake scanner; log an ERROR when there is no scanner (AC3).

    Outside ``ENVIRONMENT=local`` (an unset ENVIRONMENT counts as production) ``SCAN_BACKEND`` may
    only be ``clamav`` (the default there).

    A missing ``SCAN_SERVICE_URL`` or ``SCAN_SERVICE_API_KEY`` does not stop the app, like a missing
    storage account: an environment whose scanner is not deployed yet must still serve everything
    else. A file that would be kept is then refused with a 503 (``app.virus_scan``), never stored
    unscanned.
    """
    if is_development_env():
        return
    backend = os.getenv("SCAN_BACKEND", "").strip().lower() or "clamav"
    if backend != "clamav":
        raise RuntimeError(
            "SCAN_BACKEND must be 'clamav' outside ENVIRONMENT=local: uploads cannot be "
            "accepted without a virus scan."
        )
    missing = [
        name
        for name in ("SCAN_SERVICE_URL", "SCAN_SERVICE_API_KEY")
        if not os.getenv(name, "").strip()
    ]
    if missing:
        log.error("virus_scan_not_configured", missing=missing)


def check_okta_lifecycle_configured() -> list[str]:
    """Log an ERROR naming the variables the Okta lifecycle hook is missing; return them.

    Outside ENVIRONMENT=local only. It does not stop the app: the rest of it works without
    them. But the hook would answer 200 to every lifecycle event while recording nothing
    (the status is not synced, a reactivated person keeps their old passkey), and Okta would
    never redeliver. The ERROR at start-up is what makes that visible.
    """
    if is_development_env():
        return []
    missing = [name for name in OKTA_LIFECYCLE_ENV if not os.getenv(name, "").strip()]
    if missing:
        log.error("okta_lifecycle_config_missing", missing=missing)
    return missing
