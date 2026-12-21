from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Response

from app.callers import WORKFLOW_RUNNER
from app.deps import get_case_service
from app.schemas import (
    AccountsOut,
    AccountsPut,
    CaseCreate,
    CaseOut,
    CaseRefOut,
    CaseSummary,
    ExternalRefPut,
    IdentifiersOut,
    IdentifiersPut,
    OwnerOut,
    OwnerPut,
    PrimaryUserPut,
    StartValuesPut,
    ValidateIn,
    ValidateOut,
    ValuesOut,
)
from app.service import CaseService

router = APIRouter(prefix="/cases", tags=["cases"])

Service = Annotated[CaseService, Depends(get_case_service)]


@router.post("", response_model=CaseOut, status_code=201)
@trusted_service_for(WORKFLOW_RUNNER)
async def create_case(body: CaseCreate, service: Service, response: Response) -> CaseOut:
    """The onboarding case of an opportunity, pinned to the published workflow of its customer
    type: 201 when this call made it, 200 (`created` false) when the opportunity already had one.
    422 `unknown_customer_type` / `tenant_not_found`, 409 `no_workflow`."""
    case, created = await service.create_case(
        body.tenant_uid, body.opportunity_id, body.customer_type
    )
    if not created:
        response.status_code = 200
    return CaseOut(case_uid=case.uid, tenant_uid=case.tenant_uid, created=created)


@router.get("/by-opportunity/{opportunity_id}", response_model=CaseRefOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def case_by_opportunity(opportunity_id: str, service: Service) -> CaseRefOut:
    case = await service.case_by_opportunity(opportunity_id)
    return CaseRefOut(case_uid=case.uid, tenant_uid=case.tenant_uid)


@router.get("/{case_uid}", response_model=CaseSummary)
@trusted_service_for(WORKFLOW_RUNNER)
async def get_case(case_uid: uuid.UUID, service: Service) -> CaseSummary:
    row = await service.get_case(case_uid)
    return CaseSummary(
        case_uid=row.uid,
        tenant_uid=row.tenant_uid,
        opportunity_id=row.opportunity_id,
        primary_user_uid=row.primary_user_uid,
        status=row.status,
    )


@router.put("/{case_uid}/primary-user", response_model=CaseSummary)
@trusted_service_for(WORKFLOW_RUNNER)
async def put_primary_user(
    case_uid: uuid.UUID, body: PrimaryUserPut, service: Service
) -> CaseSummary:
    """Link the user the onboarding made as its primary user (422 `user_not_in_tenant`: the user
    is not a member of the case's tenant, which also covers a user that does not exist)."""
    await service.set_primary_user(case_uid, body.user_uid)
    return await get_case(case_uid, service)


@router.put("/{case_uid}/owner", response_model=OwnerOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def put_owner(case_uid: uuid.UUID, body: OwnerPut, service: Service) -> OwnerOut:
    """Give the case to a specialist (it replaces the earlier owner). 404 `case_not_found`, 422
    `owner_not_allowed` (not an active internal user). Safe to repeat. This route trusts the runner
    for the rest (a role in the case's tenant): the runner asks user-service before it calls."""
    previous = await service.set_owner(case_uid, body.user_uid)
    return OwnerOut(
        case_uid=case_uid, owner_user_uid=body.user_uid, previous_owner_user_uid=previous
    )


@router.put("/{case_uid}/accounts", response_model=AccountsOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def put_accounts(case_uid: uuid.UUID, body: AccountsPut, service: Service) -> AccountsOut:
    """The parent account and child sites, with their Salesforce ids and the sites' own values.
    409 `salesforce_id_in_use`, 422 `invalid_site_value`."""
    made, total = await service.put_accounts(case_uid, body.accounts, body.source_system)
    return AccountsOut(accounts_created=made, accounts=total)


@router.put("/{case_uid}/start-values", response_model=ValuesOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def put_start_values(
    case_uid: uuid.UUID, body: StartValuesPut, service: Service
) -> ValuesOut:
    """The start event's values as a baseline (never supersedes a value that is there). 422
    `invalid_values` names keys only."""
    recorded = await service.put_start_values(
        case_uid, body.values, body.source.value, body.source_system
    )
    return ValuesOut(values_recorded=recorded)


@router.put("/{case_uid}/identifiers", response_model=IdentifiersOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def put_identifiers(
    case_uid: uuid.UUID, body: IdentifiersPut, service: Service
) -> IdentifiersOut:
    """The customer's numbers (the NPI only: 422 `identifier_not_allowed` for any other)."""
    recorded = await service.put_identifiers(
        case_uid, body.identifiers, body.source_system, body.status.value
    )
    return IdentifiersOut(identifiers_recorded=recorded)


@router.put("/{case_uid}/external-refs", status_code=204)
@trusted_service_for(WORKFLOW_RUNNER)
async def put_external_ref(case_uid: uuid.UUID, body: ExternalRefPut, service: Service) -> Response:
    await service.put_external_ref(case_uid, body.system, body.id)
    return Response(status_code=204)


@router.post("/{case_uid}/workflow/init", status_code=204)
@trusted_service_for(WORKFLOW_RUNNER)
async def init_workflow(case_uid: uuid.UUID, service: Service) -> Response:
    await service.init_workflow(case_uid)
    return Response(status_code=204)


@router.post("/{case_uid}/workflow/start", status_code=204)
@trusted_service_for(WORKFLOW_RUNNER)
async def start_workflow(case_uid: uuid.UUID, service: Service) -> Response:
    await service.start_workflow(case_uid)
    return Response(status_code=204)


@router.post("/{case_uid}/records/validate", response_model=ValidateOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def validate_records(case_uid: uuid.UUID, body: ValidateIn, service: Service) -> ValidateOut:
    """Read-only check of the case's own records; the codes of what is wrong (empty: fine)."""
    problems = await service.validate_records(
        case_uid, body.required_values, body.required_identifiers
    )
    return ValidateOut(problems=problems)
