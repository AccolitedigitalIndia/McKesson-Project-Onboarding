"""Business logic between the case routes and ``CaseRepository``.

Routes call this class, never the repository. The rules are the ones the workflow runner applied
in-process before this service existed (``CreateOnboarding``, ``CreateAccount``, ``RecordValues``,
``RecordIdentifier``, ``AddExternalRef`` and the S01 operations): they were moved, not changed.
One structured event per successful write, with ids, counts and field KEYS only (never a value),
and the ``duration_ms`` of the database work (ADR-0005). Every method commits once, at its end, so
a refusal part-way leaves nothing behind.
"""

from __future__ import annotations

import uuid
from typing import Any

from mckesson_logging import get_logger

from app.audit import Stopwatch
from app.errors import ApiError
from app.repository import CaseRef, CaseRepository, CaseRow, coerce
from app.schemas import AccountIn

log = get_logger(__name__)

# The site-level data fields an account entry may carry (see ``AccountIn``).
SITE_FIELDS = ("address", "dea_number", "license_state", "license_type")
# The identifier types the start-values route records.
START_IDENTIFIER_TYPES = frozenset({"npi"})


class CaseService:
    def __init__(self, repo: CaseRepository) -> None:
        self._repo = repo

    async def _case(self, case_uid: uuid.UUID, *, lock: bool = False) -> CaseRow:
        """The case; ``lock`` also takes the case's write lock (until commit), for a route that
        writes its records."""
        if lock:
            await self._repo.lock_case(case_uid)
        case = await self._repo.case_by_uid(case_uid)
        if case is None:
            raise ApiError(404, "case_not_found", "No onboarding case has that uid")
        return case

    # ------------------------------------------------------------------ the case
    async def create_case(
        self, tenant_uid: uuid.UUID, opportunity_id: str, customer_type: str
    ) -> tuple[CaseRef, bool]:
        """The onboarding for the opportunity, in the tenant, on the published workflow of its
        type. An opportunity that already has an onboarding does not start a second one."""
        watch = Stopwatch()
        # A re-sent start event finds its case first: a workflow unpublished since, or a type
        # renamed, must not turn the repeat into an error.
        existing = await self._repo.case_by_opportunity(opportunity_id)
        if existing is not None:
            if existing.tenant_uid != tenant_uid:
                log.warning(
                    "opportunity_in_other_tenant",
                    opportunity_id=opportunity_id,
                    onboarding_case_uid=existing.uid,
                    tenant_uid=existing.tenant_uid,
                    requested_tenant_uid=tenant_uid,
                )
                raise ApiError(
                    409,
                    "opportunity_in_other_tenant",
                    "The opportunity already has an onboarding in another tenant",
                )
            log.info(
                "onboarding_case_found",
                onboarding_case_uid=existing.uid,
                tenant_uid=existing.tenant_uid,
                duration_ms=watch.ms,
            )
            return existing, False
        if not await self._repo.external_tenant_exists(tenant_uid):
            # Not found and "is a McKesson tenant" look the same: a customer tenant is required.
            log.warning("tenant_not_found", tenant_uid=tenant_uid, opportunity_id=opportunity_id)
            raise ApiError(422, "tenant_not_found", "The tenant does not exist")
        customer_type_uid = await self._repo.customer_type_uid(customer_type)
        if customer_type_uid is None:
            raise ApiError(422, "unknown_customer_type", "The customer type is not known")
        version = await self._repo.current_version_uid(customer_type_uid)
        if version is None:
            raise ApiError(
                409,
                "no_workflow",
                "No published workflow version is assigned to this customer type",
            )
        case, created = await self._repo.create_case(
            tenant_uid, opportunity_id, customer_type_uid, version
        )
        if not created and case.tenant_uid != tenant_uid:
            # Nothing was written (the insert found the opportunity taken). Refused with no id in
            # the body: the caller must not learn which tenant, or which case, holds it.
            log.warning(
                "opportunity_in_other_tenant",
                opportunity_id=opportunity_id,
                onboarding_case_uid=case.uid,
                tenant_uid=case.tenant_uid,
                requested_tenant_uid=tenant_uid,
            )
            raise ApiError(
                409,
                "opportunity_in_other_tenant",
                "The opportunity already has an onboarding in another tenant",
            )
        await self._repo.commit()
        log.info(
            "onboarding_case_created" if created else "onboarding_case_found",
            onboarding_case_uid=case.uid,
            tenant_uid=case.tenant_uid,
            duration_ms=watch.ms,
        )
        return case, created

    async def case_by_opportunity(self, opportunity_id: str) -> CaseRef:
        case = await self._repo.case_by_opportunity(opportunity_id)
        if case is None:
            raise ApiError(404, "case_not_found", "No onboarding case has that opportunity")
        return case

    async def get_case(self, case_uid: uuid.UUID) -> CaseRow:
        return await self._case(case_uid)

    async def set_primary_user(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> None:
        watch = Stopwatch()
        case = await self._case(case_uid, lock=True)
        if not await self._repo.user_in_tenant(user_uid, case.tenant_uid):
            log.warning(
                "primary_user_refused", onboarding_case_uid=case.uid, reason="not_in_tenant"
            )
            raise ApiError(
                422, "user_not_in_tenant", "The user is not a member of the case's tenant"
            )
        kind = await self._repo.user_kind(user_uid)
        if kind is None or kind[0] != "external":
            log.warning("primary_user_refused", onboarding_case_uid=case.uid, reason="not_external")
            raise ApiError(
                422, "user_not_external", "The primary user must be an external (customer) user"
            )
        if not kind[1]:
            log.warning("primary_user_refused", onboarding_case_uid=case.uid, reason="not_primary")
            raise ApiError(
                422, "user_not_primary", "The user is not marked as a primary user of the customer"
            )
        await self._repo.set_case_primary_user(case.uid, user_uid)
        await self._repo.commit()
        log.info(
            "case_primary_user_linked",
            onboarding_case_uid=case.uid,
            user_uid=user_uid,
            duration_ms=watch.ms,
        )

    async def set_owner(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> uuid.UUID | None:
        """Give the case to this specialist; returns the one who had it before, if any. A later
        assignment replaces the earlier one, and the same one again changes nothing. Who may be
        given a case (which role) is the runner's decision, from user-service; this rechecks that
        the user is active staff of the case's tenant with an active role, so a call that skipped
        the runner cannot give a case to anyone else."""
        watch = Stopwatch()
        case = await self._case(case_uid, lock=True)
        if not await self._repo.may_own_case(user_uid, case.uid):
            log.warning("case_owner_refused", onboarding_case_uid=case.uid, owner_user_uid=user_uid)
            raise ApiError(
                422,
                "owner_not_allowed",
                "The owner must be an active internal user with a role in the case's tenant",
            )
        previous = await self._repo.case_owner(case.uid)
        if previous != user_uid:
            await self._repo.set_case_owner(case.uid, user_uid)
        await self._repo.commit()
        log.info(
            "case_owner_assigned",
            onboarding_case_uid=case.uid,
            owner_user_uid=user_uid,
            previous_owner_user_uid=previous,
            changed=previous != user_uid,
            duration_ms=watch.ms,
        )
        return previous

    # ------------------------------------------------------------------ accounts
    async def put_accounts(
        self, case_uid: uuid.UUID, accounts: list[AccountIn], source_system: str
    ) -> tuple[int, int]:
        """The parent account and its child sites, with the Salesforce id of each kept in
        ``external_ref`` and the site's own values kept against it. The same request again finds
        what it made. Nothing is made if a Salesforce id belongs to another onboarding."""
        watch = Stopwatch()
        row = await self._case(case_uid, lock=True)
        case = CaseRef(row.uid, row.tenant_uid)
        parent = next(a for a in accounts if a.parent is None)  # the schema guarantees one
        held = await self._repo.parent_salesforce_id(case.uid)
        if held is not None and parent.salesforce_id and parent.salesforce_id != held:
            # The onboarding's parent account is one customer: a request that names it with
            # another Salesforce id is another customer's, not a correction.
            log.warning("parent_account_conflict", onboarding_case_uid=case.uid)
            raise ApiError(
                409,
                "parent_account_conflict",
                "The parent account of this onboarding already has another Salesforce id",
            )
        for entry in accounts:  # check them all first: nothing is made if one is taken
            await self._claim_id(case, entry)
        made = 0
        parent_uid, was_made = await self._repo.create_account(case, parent.key, parent.name, None)
        made += int(was_made)
        await self._account_extras(case, parent, parent_uid, source_system)
        for child in (a for a in accounts if a.parent is not None):
            uid, was_made = await self._repo.create_account(case, child.key, child.name, parent_uid)
            made += int(was_made)
            await self._account_extras(case, child, uid, source_system)
        await self._repo.commit()
        log.info(
            "case_accounts_put",
            onboarding_case_uid=case.uid,
            accounts=len(accounts),
            accounts_created=made,
            duration_ms=watch.ms,
        )
        return made, len(accounts)

    async def _claim_id(self, case: CaseRef, entry: AccountIn) -> None:
        """Refuse a Salesforce id that another onboarding already holds. Without this the id
        would be silently left off the new account (the external reference is unique), and the
        account could never be found by its id."""
        if not entry.salesforce_id:
            return
        owner = await self._repo.external_ref_owner("salesforce", entry.salesforce_id)
        if owner is not None and owner != case.uid:
            log.warning("salesforce_id_in_use", onboarding_case_uid=case.uid, account_key=entry.key)
            raise ApiError(
                409,
                "salesforce_id_in_use",
                f"The Salesforce Account id of {entry.key} already belongs to another onboarding",
            )

    async def _add_ref(
        self,
        case: CaseRef,
        system: str,
        external_id: str,
        code: str,
        account_uid: uuid.UUID | None = None,
    ) -> None:
        """Record the id. The owner checks run before this under a lock of one case only, so two
        onboardings can still reach the insert together: the one that finds the id taken by another
        onboarding is refused, never left without the id."""
        if await self._repo.add_external_ref(case, system, external_id, account_uid):
            return
        owner = await self._repo.external_ref_owner(system, external_id)
        if owner is not None and owner != case.uid:
            log.warning(code, onboarding_case_uid=case.uid, system=system)
            raise ApiError(409, code, "That id already belongs to another onboarding")
        if owner == case.uid and account_uid is not None:
            holder = await self._repo.external_ref_account(system, external_id)
            if holder is not None and holder != account_uid:
                # another account of this same onboarding has it: never skip it silently
                log.warning(code, onboarding_case_uid=case.uid, system=system)
                raise ApiError(409, code, "That id already belongs to another account")

    async def _account_extras(
        self, case: CaseRef, entry: AccountIn, account_uid: uuid.UUID, source_system: str
    ) -> None:
        if entry.salesforce_id:
            await self._add_ref(
                case,
                "salesforce",
                entry.salesforce_id,
                "salesforce_id_in_use",
                account_uid,
            )
        await self._site_values(case, entry, account_uid, source_system)

    async def _site_values(
        self, case: CaseRef, entry: AccountIn, account_uid: uuid.UUID, source_system: str
    ) -> None:
        """What the site brings itself, kept as the account's own values (source sales)."""
        given = {k: getattr(entry, k) for k in SITE_FIELDS if getattr(entry, k) is not None}
        if not given:
            return
        fields = await self._repo.data_fields(list(given))
        for key, value in given.items():
            field = fields.get(key)
            stored = coerce(field.data_type, value) if field is not None else None
            if field is None or stored is None:
                raise ApiError(
                    422,
                    "invalid_site_value",
                    f"The site {entry.key} has a value for {key} that is not valid",
                )
            await self._repo.record_value(
                case, field, stored[0], stored[1], "sales", source_system, account_uid=account_uid
            )

    # ------------------------------------------------------------------ values and numbers
    async def put_start_values(
        self, case_uid: uuid.UUID, values: dict[str, Any], source: str, source_system: str
    ) -> int:
        """The start event's values as version 1 (a baseline: a field that has a value is left
        alone). Every key must be a data field and every value of its type, or none is written."""
        watch = Stopwatch()
        row = await self._case(case_uid, lock=True)
        case = CaseRef(row.uid, row.tenant_uid)
        fields = await self._repo.data_fields(list(values))
        unknown = sorted(set(values) - set(fields))
        stored = {k: coerce(fields[k].data_type, v) for k, v in values.items() if k in fields}
        wrong_type = sorted(k for k, s in stored.items() if s is None)
        if unknown or wrong_type:
            raise ApiError(
                422,
                "invalid_values",
                "values must be data fields of their type. "
                f"Unknown: {', '.join(unknown) or 'none'}. "
                f"Wrong type: {', '.join(wrong_type) or 'none'}",
            )
        recorded = 0
        for key, pair in stored.items():
            assert pair is not None  # checked above
            if await self._repo.record_value(
                case, fields[key], pair[0], pair[1], source, source_system, only_if_absent=True
            ):
                recorded += 1
        await self._repo.commit()
        log.info(
            "case_start_values_put",
            onboarding_case_uid=case.uid,
            values=len(values),
            values_recorded=recorded,
            duration_ms=watch.ms,
        )
        return recorded

    async def put_identifiers(
        self, case_uid: uuid.UUID, identifiers: dict[str, str], source_system: str, status: str
    ) -> int:
        """The numbers of the customer (the NPI only here): a row of ``runtime.tenant_id`` for
        the tenant of the onboarding, kept after the onboarding ends. The same value again
        changes nothing, unless it was unverified and this verifies it."""
        watch = Stopwatch()
        row = await self._case(case_uid, lock=True)
        if outside := sorted(set(identifiers) - START_IDENTIFIER_TYPES):
            raise ApiError(
                422,
                "identifier_not_allowed",
                f"This route may only record: {', '.join(sorted(START_IDENTIFIER_TYPES))}. "
                f"Not allowed: {', '.join(outside)}",
            )
        recorded = 0
        for id_type, value in identifiers.items():
            if await self._repo.record_identifier(
                row.tenant_uid, row.uid, id_type, value, source_system, status
            ):
                recorded += 1
        await self._repo.commit()
        log.info(
            "case_identifiers_put",
            onboarding_case_uid=row.uid,
            identifiers=len(identifiers),
            identifiers_recorded=recorded,
            duration_ms=watch.ms,
        )
        return recorded

    async def put_external_ref(self, case_uid: uuid.UUID, system: str, external_id: str) -> None:
        """The opportunity's id in another system, so later events from it find the onboarding."""
        watch = Stopwatch()
        row = await self._case(case_uid, lock=True)
        owner = await self._repo.external_ref_owner(system, external_id)
        if owner is not None and owner != row.uid:
            log.warning("external_ref_in_use", onboarding_case_uid=row.uid, system=system)
            raise ApiError(
                409, "external_ref_in_use", "That id already belongs to another onboarding"
            )
        await self._add_ref(
            CaseRef(row.uid, row.tenant_uid), system, external_id, "external_ref_in_use"
        )
        await self._repo.commit()
        log.info(
            "case_external_ref_put",
            onboarding_case_uid=row.uid,
            system=system,
            duration_ms=watch.ms,
        )

    # ------------------------------------------------------------------ the workflow
    async def init_workflow(self, case_uid: uuid.UUID) -> None:
        """What the framework needs to run the onboarding: its parent account, which every
        account-scope step runs for. Created from the tenant if no accounts were put."""
        watch = Stopwatch()
        row = await self._case(case_uid, lock=True)
        await self._repo.parent_account(row.uid, row.tenant_uid)
        await self._repo.commit()
        log.info("case_workflow_initialised", onboarding_case_uid=row.uid, duration_ms=watch.ms)

    async def start_workflow(self, case_uid: uuid.UUID) -> None:
        watch = Stopwatch()
        row = await self._case(case_uid)
        await self._repo.start_case(row.uid)
        await self._repo.commit()
        log.info("case_workflow_started", onboarding_case_uid=row.uid, duration_ms=watch.ms)

    async def validate_records(
        self,
        case_uid: uuid.UUID,
        required_values: list[str],
        required_identifiers: list[str],
    ) -> list[str]:
        """The codes of what is wrong with the case's own records (nothing is written): the
        parent account, each site's Salesforce id, the required values and numbers. The user
        checks (the contact, the one primary) are not here: they belong to user-service and the
        runner adds them. Codes only, never a value."""
        watch = Stopwatch()
        row = await self._case(case_uid)
        problems: list[str] = []
        if not await self._repo.count_parent_accounts(row.uid):
            problems.append("parent_account_missing")
        if await self._repo.count_sites_without_salesforce_id(row.uid):
            problems.append("site_salesforce_id_missing")
        have_values = await self._repo.current_value_keys(row.uid)
        problems += [f"{key}_missing" for key in required_values if key not in have_values]
        have_numbers = await self._repo.identifier_types(row.tenant_uid)
        problems += [f"{key}_missing" for key in required_identifiers if key not in have_numbers]
        log.info(
            "case_records_validated",
            onboarding_case_uid=row.uid,
            problems=problems,
            duration_ms=watch.ms,
        )
        return problems
