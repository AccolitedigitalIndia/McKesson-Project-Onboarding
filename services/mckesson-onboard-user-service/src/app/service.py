"""Business logic between the user routes and ``UserRepository``.

Routes call this class, never the repository. Logging lives here, not in the repository: one
structured event per successful write, with ids and field names (never values) and the
``duration_ms`` of the database call. Database rules surface as ``IntegrityError`` /
``LastTenantError`` and are mapped to HTTP errors by the routes, because that mapping is
HTTP-specific. Reads are covered by the per-request line the correlation middleware writes.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from mckesson_db.constants import SUPER_TENANT_UID, UserStatus, UserType
from mckesson_db.models import Tenant, User
from mckesson_logging import get_logger
from sqlalchemy.exc import IntegrityError

from app.audit import Stopwatch, changed_fields
from app.errors import InactiveDaysRequiredError, actor_not_found_error, map_integrity_error
from app.repository import (
    BouncedInvitation,
    BounceOutcome,
    ContactMembership,
    OktaEventResult,
    StaffInTenant,
    UserRepository,
)
from app.schemas import InactiveUserReport, InactiveUserReportItem, UserCreate, UserOut

log = get_logger(__name__)


class UserService:
    def __init__(self, repo: UserRepository, inactive_days_default: int | None = None) -> None:
        self._repo = repo
        self._inactive_days_default = inactive_days_default

    async def create(self, data: UserCreate, actor: uuid.UUID | None) -> User:
        watch = Stopwatch()
        user = await self._repo.create(data, actor)
        log.info("user_created", user_uid=user.uid, user_type=user.user_type, duration_ms=watch.ms)
        return user

    async def get(self, uid: uuid.UUID) -> User | None:
        return await self._repo.get(uid)

    async def list_users(
        self,
        *,
        tenant_uid: uuid.UUID | None,
        user_type: UserType | None,
        status: UserStatus | None,
        email: str | None,
        limit: int,
        offset: int,
        q: str | None = None,
    ) -> tuple[list[User], int]:
        return await self._repo.list_users(
            tenant_uid=tenant_uid,
            user_type=user_type,
            status=status,
            email=email,
            limit=limit,
            offset=offset,
            q=q,
        )

    async def update(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> User | None:
        watch = Stopwatch()
        user = await self._repo.update(uid, changes, actor)
        if user is not None and changes:  # an empty PATCH writes nothing worth an audit line
            log.info(
                "user_updated", user_uid=uid, fields=changed_fields(changes), duration_ms=watch.ms
            )
        return user

    async def update_okta(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> User | None:
        watch = Stopwatch()
        user = await self._repo.update_okta(uid, changes, actor)
        if user is not None:
            log.info(
                "user_okta_details_updated",
                user_uid=uid,
                fields=changed_fields(changes),
                duration_ms=watch.ms,
            )
        return user

    async def set_status(
        self, uid: uuid.UUID, status: UserStatus, actor: uuid.UUID | None
    ) -> User | None:
        watch = Stopwatch()
        user, changed = await self._repo.set_status(uid, status, actor)
        if changed:  # the repository wrote something; a no-op is not a transition
            log.info("user_status_changed", user_uid=uid, new_status=status, duration_ms=watch.ms)
        return user

    async def ensure_tenant(
        self, tenant_code: str, name: str, actor: uuid.UUID | None
    ) -> tuple[Tenant, bool]:
        """The customer tenant with this code (made if missing) and whether this call made it."""
        watch = Stopwatch()
        tenant, created = await self._repo.ensure_external_tenant(tenant_code, name, actor)
        if created:
            log.info(
                "tenant_created",
                tenant_uid=tenant.uid,
                tenant_code=tenant_code,
                duration_ms=watch.ms,
            )
        return tenant, created

    async def get_tenant(self, uid: uuid.UUID) -> Tenant | None:
        watch = Stopwatch()
        tenant = await self._repo.get_tenant(uid)
        log.debug("tenant_read", tenant_uid=uid, found=tenant is not None, duration_ms=watch.ms)
        return tenant

    async def list_tenants(self, uids: list[uuid.UUID]) -> list[Tenant]:
        watch = Stopwatch()
        tenants = await self._repo.list_tenants(uids)
        log.info("tenants_listed", requested=len(uids), returned=len(tenants), duration_ms=watch.ms)
        return tenants

    async def customer_tenants_named(self, name: str) -> list[Tenant]:
        """The customer tenants with this name (case and edge spaces ignored)."""
        watch = Stopwatch()
        tenants = await self._repo.external_tenants_named(name)
        log.debug("tenants_searched_by_name", returned=len(tenants), duration_ms=watch.ms)
        return tenants

    async def mark_invited(self, uid: uuid.UUID, actor: uuid.UUID | None) -> User | None:
        """``pending_approval`` -> ``invited`` (the first invitation is being sent). Idempotent."""
        watch = Stopwatch()
        user, changed = await self._repo.mark_invited(uid, actor)
        if changed:  # a repeat call, or a user that was not pending, writes nothing
            log.info(
                "user_status_changed",
                user_uid=uid,
                old_status=UserStatus.PENDING_APPROVAL,
                new_status=UserStatus.INVITED,
                duration_ms=watch.ms,
            )
        return user

    async def tenant_uid_for_code(
        self,
        tenant_code: str,
        *,
        create: bool = False,
        actor: uuid.UUID | None = None,
        name: str | None = None,
    ) -> uuid.UUID:
        """The uid of the tenant with this code; with `create`, a missing one is made."""
        watch = Stopwatch()
        tenant_uid, created = await self._repo.tenant_uid_for_code(
            tenant_code, create=create, actor=actor, name=name
        )
        if created:
            log.info(
                "tenant_created",
                tenant_uid=tenant_uid,
                tenant_code=tenant_code,
                duration_ms=watch.ms,
            )
        return tenant_uid

    async def create_customer_tenant(
        self, tenant_code: str, name: str, salesforce_account_id: str, actor: uuid.UUID | None
    ) -> tuple[uuid.UUID, bool]:
        watch = Stopwatch()
        tenant_uid, created = await self._repo.create_customer_tenant(
            tenant_code, name, salesforce_account_id, actor
        )
        log.info(
            "customer_tenant_created" if created else "customer_tenant_found",
            tenant_uid=tenant_uid,
            duration_ms=watch.ms,
        )
        return tenant_uid, created

    async def put_primary_contact(
        self,
        tenant_uid: uuid.UUID,
        *,
        email: str,
        display_name: str,
        current_user_uid: uuid.UUID | None,
        actor: uuid.UUID | None,
    ) -> tuple[uuid.UUID, str, bool]:
        watch = Stopwatch()
        for attempt in (1, 2):
            try:
                user_uid, outcome, is_primary = await self._repo.put_primary_contact(
                    tenant_uid,
                    email=email,
                    display_name=display_name,
                    current_user_uid=current_user_uid,
                    actor=actor,
                )
                break
            except IntegrityError as exc:
                # the same address was made by a request for another tenant a moment ago (the
                # lock is per tenant): the second look finds that user and links it
                await self._repo.rollback()
                actor_error = actor_not_found_error(exc)
                if actor_error is not None:
                    raise actor_error from exc  # retrying cannot make the actor exist
                if attempt == 2:
                    raise map_integrity_error(exc) from exc

        log.info(
            "primary_contact_put",
            tenant_uid=tenant_uid,
            user_uid=user_uid,
            outcome=outcome,
            is_primary=is_primary,
            duration_ms=watch.ms,
        )
        return user_uid, outcome, is_primary

    async def primary_users_of_tenant(self, tenant_uid: uuid.UUID) -> tuple[list[uuid.UUID], int]:
        return await self._repo.primary_users_of_tenant(tenant_uid)

    async def staff_in_tenant(self, uid: uuid.UUID, tenant_uid: uuid.UUID) -> StaffInTenant | None:
        return await self._repo.staff_in_tenant(uid, tenant_uid)

    async def add_tenant(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> User | None:
        watch = Stopwatch()
        user = await self._repo.add_tenant(uid, tenant_uid, actor)
        if user is not None:
            log.info("tenant_added", user_uid=uid, tenant_uid=tenant_uid, duration_ms=watch.ms)
            if tenant_uid == SUPER_TENANT_UID:
                # A member of the super tenant sees the data of every tenant: say so in its own
                # event, with who did it, so an audit can find every such grant.
                log.warning(
                    "super_tenant_member_added",
                    user_uid=uid,
                    tenant_uid=tenant_uid,
                    actor_uid=actor,
                )
        return user

    async def remove_tenant(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID, actor: uuid.UUID | None = None
    ) -> bool:
        watch = Stopwatch()
        removed = await self._repo.remove_tenant(uid, tenant_uid)
        if removed:
            log.info("tenant_removed", user_uid=uid, tenant_uid=tenant_uid, duration_ms=watch.ms)
            if tenant_uid == SUPER_TENANT_UID:
                log.warning(
                    "super_tenant_member_removed",
                    user_uid=uid,
                    tenant_uid=tenant_uid,
                    actor_uid=actor,
                )
        return removed

    async def bounced_invitations(
        self, limit: int, after: tuple[datetime, uuid.UUID] | None
    ) -> list[BouncedInvitation]:
        watch = Stopwatch()
        rows = await self._repo.bounced_invitations(limit, after)
        log.info(
            "invitation_bounces_listed",
            returned=len(rows),
            limit=limit,
            continued=after is not None,
            duration_ms=watch.ms,
        )
        return rows

    async def display_names(self, uids: list[uuid.UUID]) -> list[tuple[uuid.UUID, str]]:
        watch = Stopwatch()
        rows = await self._repo.display_names(uids)
        log.info(
            "display_names_read", requested=len(uids), returned=len(rows), duration_ms=watch.ms
        )
        return rows

    async def contact_membership(self, uid: uuid.UUID) -> ContactMembership | None:
        watch = Stopwatch()
        found = await self._repo.contact_membership(uid)
        log.info(
            "contact_membership_read",
            user_uid=uid,
            found=found is not None,
            duration_ms=watch.ms,
        )
        return found

    async def record_invitation_bounce(
        self,
        email: str,
        okta_event_id: str,
        occurred_at: datetime | None,
        actor: uuid.UUID | None,
    ) -> User | None:
        """``None`` when there is no pending invitation to mark (the route answers 404)."""
        watch = Stopwatch()
        user, outcome = await self._repo.mark_invitation_bounced(
            email, okta_event_id, occurred_at, actor
        )
        if user is None:
            return None
        if outcome is BounceOutcome.NO_ADDON_INFO:
            log.warning(
                "invitation_bounce_not_recorded",
                user_uid=user.uid,
                reason=outcome.value,
                duration_ms=watch.ms,
            )
            return None
        log.info(
            "invitation_bounce_processed",
            user_uid=user.uid,
            outcome=outcome.value,
            duration_ms=watch.ms,
        )
        return user

    async def apply_okta_status_event(
        self,
        *,
        okta_user_id: str,
        okta_event_id: str,
        event_type: str,
        occurred_at: datetime,
        okta_status: str | None = None,
        actor: uuid.UUID | None,
    ) -> OktaEventResult:
        """An Okta lifecycle event for the user with that Okta id (bff-customer's event hook).

        Ids, types and statuses are logged; never the email or name.
        """
        watch = Stopwatch()
        result = await self._repo.apply_okta_status_event(
            okta_user_id=okta_user_id,
            okta_event_id=okta_event_id,
            event_type=event_type,
            occurred_at=occurred_at,
            okta_status=okta_status,
            actor=actor,
        )
        if result.user is None:
            log.info(
                "okta_status_event_unmatched",
                event_type=event_type,
                event_id=okta_event_id,
                okta_user_id=okta_user_id,
                duration_ms=watch.ms,
            )
            return result
        log.info(
            "okta_status_event_processed",
            user_uid=result.user.uid,
            event_type=event_type,
            event_id=okta_event_id,
            okta_status=okta_status,
            outcome=result.outcome,
            duplicate=result.duplicate,
            status_before=result.status_before,
            status_after=result.user.status,
            duration_ms=watch.ms,
        )
        if not result.duplicate and result.status_before != result.user.status:
            log.info(
                "user_status_changed",
                user_uid=result.user.uid,
                new_status=result.user.status,
                source="okta",
                duration_ms=watch.ms,
            )
        return result

    async def mark_okta_factors_reset(self, okta_event_id: str) -> bool:
        """The factor reset of an Okta event was done (bff-customer): a redelivery skips it."""
        watch = Stopwatch()
        found = await self._repo.mark_okta_factors_reset(okta_event_id)
        log.info(
            "okta_factors_reset_recorded",
            event_id=okta_event_id,
            found=found,
            duration_ms=watch.ms,
        )
        return found

    async def clear_invitation_bounce(self, uid: uuid.UUID, actor: uuid.UUID | None) -> User | None:
        watch = Stopwatch()
        user = await self._repo.clear_invitation_bounce(uid, actor)
        if user is not None:
            log.info("invitation_bounce_cleared", user_uid=uid, duration_ms=watch.ms)
        return user

    async def list_inactive(
        self, *, days: int | None, user_type: UserType | None, limit: int, offset: int
    ) -> InactiveUserReport:
        """Active users with no sign-in for ``days`` days, longest-inactive first.

        ``days`` falls back to the configured window; with neither, raises
        ``InactiveDaysRequiredError`` (nothing is guessed).
        """
        if days is None:
            days = self._inactive_days_default
        if days is None:
            raise InactiveDaysRequiredError
        watch = Stopwatch()
        now = datetime.now(UTC)  # one instant for the cutoff and for every age in the report
        rows, total = await self._repo.list_inactive(
            days=days, user_type=user_type, limit=limit, offset=offset, now=now
        )
        log.info(
            "inactive_users_listed",
            days=days,
            total=total,
            returned=len(rows),
            duration_ms=watch.ms,
        )
        items = [
            InactiveUserReportItem(
                uid=user.uid,
                user_type=user.user_type,
                email=user.email,
                display_name=user.display_name,
                status=user.status,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
                inactive_since=since,
                days_inactive=(now - since).days,
                tenant_uids=UserOut.model_validate(user).tenant_uids,  # one ordering rule
            )
            for user, since in rows
        ]
        return InactiveUserReport(days=days, items=items, total=total, limit=limit, offset=offset)
