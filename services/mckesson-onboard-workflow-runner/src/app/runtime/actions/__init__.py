"""The prerequisite actions, and the factory that builds them.

Which actions an event type runs is data (``config.event_prerequisite_action``). What each one does
is a class here, and ``ActionFactory`` builds the right one for a configured row.

=====================  =========================================================================
``check_start_event``  the start event's shape (422) and the existing-customer gate (no params)
``create_tenant``      the customer's new tenant, for the opportunity (no params)
``create_onboarding``  the onboarding for the opportunity, in that tenant (no params)
``create_user``        the contact as a user of the tenant, ``pending_approval``
``record_values``      the event's values as new versions, ``{"source": "sales"}``
``record_decision``    a decision about the onboarding, ``{"kind": ..., "outcome_from": "status"}``
``add_external_ref``   the subject's id against the onboarding, ``{"system": "docusign"}``
``record_identifier``  the event's identifiers as numbers of the customer, ``{"types": ["hin"]}``
=====================  =========================================================================

``record_document``    a document uploaded, scanned, checked, signed or received,
                       ``{"mode": "uploaded"|"checked"|"signed"|"received"}``

``record_value_check`` the check of one value (S07): the status is the result, ``data.field_key``
                       the field

``create_account``     the parent account and its child sites, from ``accounts`` (no params)

``restart_step``       a new run of a step, so its actions run again, ``{"step": "S01"}``

``complete_tasks``     closes a step's open tasks (by title) once the documents are in order,
                       ``{"step": "S09", "title": "...", "require_signed": ["w_9"]}``

To add a kind of action: add it to ``EventActionType`` (and the table's CHECK), write a class that
sets ``action_type`` and ``params_model`` and implements ``execute``, and list it in
``default_factory``.
"""

from __future__ import annotations

from app.clients import ServiceClients
from app.runtime.actions.assign import AssignOwner
from app.runtime.actions.base import ActionExecutor, Context, NoParams
from app.runtime.actions.factory import ActionFactory
from app.runtime.actions.onboarding import CreateOnboarding
from app.runtime.actions.records import (
    RecordDecision,
    RecordDocument,
    RecordIdentifier,
    RecordValueCheck,
    RecordValues,
)
from app.runtime.actions.restart import RestartStep
from app.runtime.actions.start_check import CheckStartEvent
from app.runtime.actions.tasks import CompleteTasks
from app.runtime.actions.tenant import CreateTenant

__all__ = [
    "ActionExecutor",
    "ActionFactory",
    "AssignOwner",
    "CheckStartEvent",
    "CompleteTasks",
    "Context",
    "CreateOnboarding",
    "CreateTenant",
    "NoParams",
    "RecordDecision",
    "RecordDocument",
    "RecordIdentifier",
    "RecordValueCheck",
    "RecordValues",
    "RestartStep",
    "default_factory",
]


def default_factory(clients: ServiceClients | None = None) -> ActionFactory:
    """A factory with every action that is written."""
    return ActionFactory(
        [
            CheckStartEvent,
            CreateTenant,
            CreateOnboarding,
            RecordValues,
            RecordDecision,
            RecordIdentifier,
            RecordDocument,
            RecordValueCheck,
            RestartStep,
            AssignOwner,
            CompleteTasks,
        ],
        clients,
    )
