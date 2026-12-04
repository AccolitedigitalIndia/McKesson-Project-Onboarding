"""Azure Communication Services Email client — PoC ONLY.

ACS_CONNECTION_STRING is a static access key for the demo; production
should use Managed Identity, not a long-lived secret. The non-deliverable
filter exists because the seed fixtures use RFC 2606 reserved addresses
(`.example`, `.invalid`, etc.) — a real product would never silently
swallow recipients on that basis. The whole module is a thin adapter:
the route owns the decision to send; this module owns the SDK call and
the reserved-domain gate.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Literal

from app.logging import get_logger

if TYPE_CHECKING:
    from azure.communication.email import EmailClient

log = get_logger(__name__)

# RFC 2606 reserved TLDs and second-level domains. Lower-cased; the check
# lower-cases incoming addresses before matching.
_RESERVED_TLDS = frozenset({".example", ".invalid", ".localhost", ".test"})
_RESERVED_DOMAINS = frozenset({"example.com", "example.net", "example.org"})

# Narrow helper-only outcome. The broader response enum on
# SubmitResponse also includes "skipped" (no email fields passed), which
# is owned by the route layer — not this module — so it's deliberately
# absent here.
AcsSendOutcome = Literal["sent", "failed", "skipped_non_deliverable"]

# Lazy singleton — avoids re-reading env and re-creating the HTTP client
# on every send. Same shape as llm.client.get_client(). Typed via the
# TYPE_CHECKING import above so call sites get real attribute checking
# without forcing an eager SDK import at module load.
_client: EmailClient | None = None


def _is_non_deliverable(email: str) -> bool:
    """True if `email` is on an RFC 2606 reserved TLD or domain."""
    if "@" not in email:
        # Defer to caller / Pydantic for malformed input. Treating as
        # "not non-deliverable" is the safer default — the SDK call will
        # fail loudly and we'll log it as a real send failure.
        return False
    domain = email.rsplit("@", 1)[1].lower()
    if domain in _RESERVED_DOMAINS:
        return True
    return any(domain.endswith(tld) for tld in _RESERVED_TLDS)


def _get_client() -> EmailClient | None:
    """Return a singleton EmailClient or None if ACS env is unset."""
    global _client  # noqa: PLW0603
    if _client is not None:
        return _client
    conn_str = os.environ.get("ACS_CONNECTION_STRING")
    if not conn_str:
        return None
    # Local import keeps the SDK out of the module load path so test
    # environments without azure-communication-email installed (or with
    # ACS env unset) don't pay the import cost.
    from azure.communication.email import EmailClient

    _client = EmailClient.from_connection_string(conn_str)
    return _client


def send_invite_email(
    *,
    recipient: str,
    subject: str,
    body: str,
    link_url: str,
) -> AcsSendOutcome:
    """Send the onboarding invite via ACS. Never raises.

    Appends an absolute link to the body before sending. Returns one of:
      - "skipped_non_deliverable": recipient is on an RFC 2606 reserved
        domain; ACS is not contacted.
      - "sent": ACS accepted the message (Succeeded poller result).
      - "failed": ACS rejected, env is unset, the SDK raised, or the
        poller settled in any non-Succeeded terminal state. The route
        treats this as non-blocking.
    """
    if _is_non_deliverable(recipient):
        log.info(
            "acs_email_skipped_non_deliverable",
            recipient_domain=recipient.rsplit("@", 1)[1].lower(),
        )
        return "skipped_non_deliverable"

    sender = os.environ.get("ACS_SENDER_ADDRESS")
    client = _get_client()
    if not sender or client is None:
        log.warning(
            "acs_email_config_missing",
            has_connection_string=client is not None,
            has_sender=bool(sender),
        )
        return "failed"

    # senderAddress must be a bare email address. ACS rejects the RFC 5322
    # `"Display Name" <email@domain>` mailbox form with a body-validation
    # error. The friendly From-name in the recipient's inbox comes from the
    # **Display Name** column on the MailFrom row in the portal — which is
    # editable on verified custom domains but locked to "DoNotReply" on
    # Azure-managed domains. For the PoC we accept the locked default.
    full_body = f"{body}\n\nOnboarding link: {link_url}"
    return _deliver(recipient, subject, full_body, sender, client)


def send_notice_email(*, recipient: str, subject: str, body: str) -> AcsSendOutcome:
    """Send a plain notice (no link) via ACS. Never raises; same outcomes as the invite."""
    if _is_non_deliverable(recipient):
        log.info(
            "acs_email_skipped_non_deliverable",
            recipient_domain=recipient.rsplit("@", 1)[1].lower(),
        )
        return "skipped_non_deliverable"
    sender = os.environ.get("ACS_SENDER_ADDRESS")
    client = _get_client()
    if not sender or client is None:
        log.warning(
            "acs_email_config_missing",
            has_connection_string=client is not None,
            has_sender=bool(sender),
        )
        return "failed"
    return _deliver(recipient, subject, body, sender, client)


def _deliver(
    recipient: str, subject: str, plain_text: str, sender: str, client: EmailClient
) -> AcsSendOutcome:
    message = {
        "senderAddress": sender,
        "recipients": {"to": [{"address": recipient}]},
        "content": {"subject": subject, "plainText": plain_text},
    }

    # 15s caps the worst-case wait so a slow region or stalled poll
    # connection can't hang a live demo. Healthy ACS sends settle in
    # ~1-3s; beyond 15s we treat it as "failed" (TimeoutError lands in
    # the broad except below) and let the FE show the non-blocking
    # warning banner.
    try:
        poller = client.begin_send(message)
        result = poller.result(timeout=15)
    except Exception as exc:  # broad on purpose — never let send break submit
        # Only log the exception type. Azure SDK transport-level errors
        # have been observed echoing the full connection string (incl.
        # accesskey=…) in the exception message; logging str(exc) would
        # leak the secret into the log aggregator. The type plus the
        # contextual structured fields are enough to triage.
        log.warning("acs_email_send_failed", error_type=type(exc).__name__)
        return "failed"

    status = getattr(result, "status", None) or (
        result.get("status") if isinstance(result, dict) else None
    )
    if status != "Succeeded":
        log.warning("acs_email_send_unsucceeded", poller_status=status)
        return "failed"

    log.info("acs_email_sent", recipient_domain=recipient.rsplit("@", 1)[1].lower())
    return "sent"
