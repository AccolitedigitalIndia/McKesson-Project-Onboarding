"""Which actions involve a mock: so the Workflow Runner can highlight them.

An action involves a mock when what it does is **not real yet**:

* an adapter operation that is simulated (``AdapterOperation.mock``, true unless the operation
  says it is real: S01's own ``onboard.*`` operations write real records), or has no adapter at
  all yet;
* an action whose sender is a mock (the invitation, the credit application, the credit package,
  the notice: each sender says ``TODO(...): MOCK``);
* a **stand-in task**: a task that exists because an outside system is not connected. A person
  does what the system would do (``STAND_IN_TASKS``). A task for work people really do (launch
  the onboarding, approve the contact, record a credit decision ...) is not a mock.

Nothing here decides anything about the workflow. It only says, for the page, what is not real.
Each entry goes away when its real implementation arrives.
"""

from __future__ import annotations

from typing import Any

from app.adapters.factory import AdapterFactory, default_adapters

# Outside systems, by the first part of the operation key, for the words.
_SYSTEMS = {
    "lexisnexis": "LexisNexis",
    "hibcc": "HIBCC",
    "npi": "The NPI registry",
    "dnb": "D&B",
    "augmentation": "The augmentation score",
    "document_ai": "Document AI",
    "value_sources": "The value check",
    "salesforce": "Salesforce",
    "docusign": "DocuSign",
    "okta": "Okta",
}

# A sender that is a mock, by action type.
SENDER_MOCKS = {
    "invite_user": "the invitation is not sent",
    "create_credit_application": "no credit application is created in Salesforce",
    "send_credit_package": "the credit package is not built or sent",
    "send_notice": "the notice is not rendered or sent",
}

# A task that stands in for an outside system, by its title: what it stands in for.
# TODO(mdm), TODO(docusign), TODO(integration): each goes when its system is connected.
STAND_IN_TASKS = {
    "Create the shell account and record the SAP account number": "stands in for MDM's work item",
    "Complete the account setup (finished request)": "stands in for MDM's work item",
    "Sign the credit application": "stands in for the customer signing in DocuSign",
    "Sign the manufacturer declaration form": "stands in for the customer signing in DocuSign",
    "Record the manufacturer response": "stands in for the manufacturer answering",
    "Confirm the account is unblocked": "stands in for Salesforce lifting the block",
    "Confirm the first order was placed": "stands in for the order system's first order",
}

_registry: AdapterFactory | None = None


def _adapters() -> AdapterFactory:
    global _registry
    if _registry is None:
        _registry = default_adapters("simulated")
    return _registry


def mock_reason(action_type: str, what: str | None) -> str | None:
    """Why the action involves a mock, in words, or None if it is real.

    ``what`` is what the action is: the adapter operation key, the task's title, the notice
    template.
    """
    if action_type == "call_adapter":
        key = what or ""
        is_mock = _adapters().is_mock(key)
        if is_mock is False:
            return None
        system = _SYSTEMS.get(key.partition(".")[0], key.partition(".")[0])
        if is_mock is None:
            return f"{system} has no adapter yet: nothing runs this"
        return f"{system} is simulated: no real system is called"
    if action_type == "create_task":
        return STAND_IN_TASKS.get(what or "")
    return SENDER_MOCKS.get(action_type)


def configured_what(action: Any, step_name: str) -> str | None:
    """What a configured (snapshot) action is, as ``mock_reason`` wants it."""
    if action.action_type == "call_adapter":
        return str(action.adapter_operation) if action.adapter_operation else None
    if action.action_type == "create_task":
        return str(action.params.get("title") or step_name)
    if action.action_type == "send_notice":
        return str(action.template) if action.template else None
    return None


def step_mocks(step: Any) -> list[str]:
    """What in a step's configured actions involves a mock: ``"<what>: <why>"``, once each."""
    found: list[str] = []
    for action in step.actions:
        what = configured_what(action, step.name)
        reason = mock_reason(action.action_type, what)
        if reason is not None:
            line = f"{what or action.action_type}: {reason}"
            if line not in found:
                found.append(line)
    return found
