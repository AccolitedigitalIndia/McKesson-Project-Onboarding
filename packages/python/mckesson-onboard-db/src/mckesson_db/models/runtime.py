"""runtime.onboarding_case: one customer onboarding case, as the workflow engine stores it.

This maps the columns of the table the migrations create. Foreign keys to ``config.*`` and to
``runtime.onboarding_case`` itself are declared in the migrations, not here: the ``config``
tables have no model yet. The table is in the ``runtime`` schema, so the class uses
``RuntimeBase``, not ``Base`` (see ``mckesson_db.base``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mckesson_db.base import RuntimeBase, RuntimeStandardColumns, retention_days_check

# runtime.task.status values (CHECK ``task_status_ck``). A task is open while it is ``open`` or
# ``in_progress``; ``done`` and ``cancelled`` are closed.
TASK_OPEN_STATUSES = ("open", "in_progress")
TASK_STATUSES = (*TASK_OPEN_STATUSES, "done", "cancelled")

# The statuses the database allows (CHECK ``onboarding_case_status_ck``).
CASE_STATUSES = ("active", "on_hold", "postponed", "cancelled", "complete")


class OnboardingCase(RuntimeStandardColumns, RuntimeBase):
    """One case. ``owner_user_uid`` is the internal user who works the case (NULL: unassigned).

    ``owning_tenant_uid`` is the internal tenant that works it (for example Provider Solutions);
    ``tenant_uid`` is the customer practice's tenant. A database trigger keeps ``owning_tenant_uid``
    to an internal tenant; ``updated_by`` must be a real user (the foreign key in the migration).
    """

    __tablename__ = "onboarding_case"

    tenant_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    opportunity_id: Mapped[str] = mapped_column(Text)
    customer_type_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    reason_code_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    workflow_version_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    next_wake_up: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parent_onboarding_case_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    site_account_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    owning_tenant_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    owner_user_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("opportunity_id", name="opportunity_id_uk"),
        CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in CASE_STATUSES)})",
            name="status",
        ),
        retention_days_check(),
    )


class Task(RuntimeStandardColumns, RuntimeBase):
    """One piece of work the workflow asks a person (or a simulated system) to do on a case.

    ``for_role`` / ``for_user_type`` say who may take it; ``for_user_uid`` is the person who has it
    (NULL: nobody yet). ``outcome`` and the completion fields are set when it is done.

    Two assignee columns exist: ``for_user_uid`` (WFE_0010) is the one the workflow runner reads and
    writes, and the one to use; ``assigned_to`` (WFE_0001, with its ``task_assigned`` index and the
    ``task_assigned_ck`` check) is legacy: nothing writes it, so every task looks unassigned there.
    Do not query it. Dropping it is a separate migration (review DB-2).
    """

    __tablename__ = "task"

    tenant_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    onboarding_case_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    workflow_step_instance_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    outbox_action_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    queue_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    title: Mapped[str] = mapped_column(Text)
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    completion_event_type: Mapped[str | None] = mapped_column(Text)
    completion_event_status: Mapped[str | None] = mapped_column(Text)
    completion_event_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    priority: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    escalation_level: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(Text)
    completed_by: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_note: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    for_role: Mapped[str | None] = mapped_column(Text)
    for_user_type: Mapped[str | None] = mapped_column(Text)
    answers: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Added by later migrations (the foreign key of ``for_user_uid`` to ``onboard.user`` is in
    # WFE_0010, not here, as for the other foreign keys of this table):
    # the person the task is given to (round robin, or the department's team lead); NULL: the role
    for_user_uid: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # WFE_0010
    task_type: Mapped[str | None] = mapped_column(Text)  # TASK_0001: config.task_type.code
    unassigned_alert_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # TASK_0003: when the lead was last alerted
    unassigned_alert_count: Mapped[int] = mapped_column(
        Integer, server_default=text("0")
    )  # TASK_0003
    unassigned_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # TASK_0003: when the task was last put back in the lead's queue
    lead_assigned: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false")
    )  # TASK_0003: a team lead gave it to a person by hand
    clock_name: Mapped[str | None] = mapped_column(Text)  # TCLK_0001: the task clock it runs on

    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in TASK_STATUSES)})",
            name="status",
        ),
        retention_days_check(),
    )
