from __future__ import annotations

from typing import Any

from app.auth import CurrentUser
from app.data.fixtures import load_archetypes, load_requirements
from authz_core import requires_any
from fastapi import APIRouter
from shared_api.schemas import ArchetypeEnum, RequirementsConfigItem

router = APIRouter()


_REQUIREMENTS_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "independent_pharmacy": {
                        "summary": "Patel archetype — first preselected items",
                        "value": [
                            {
                                "id": "digital_credit_application",
                                "label": "Digital Credit Application",
                                "description": (
                                    "Complete financial profile and credit authorization."
                                ),
                                "category": "financial_documentation",
                                "scopeNote": "Required for accounts >$500K annually",
                                "fieldRef": None,
                                "required": True,
                                "preselected": True,
                                "appliesToArchetypes": [
                                    "healthcare_network",
                                    "gpo",
                                    "independent_pharmacy",
                                    "ltc_facility",
                                    "other",
                                ],
                            }
                        ],
                    }
                }
            }
        }
    },
    422: {
        "description": "archetype query param failed enum validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "enum",
                            "loc": ["query", "archetype"],
                            "msg": (
                                "Input should be 'healthcare_network', 'gpo', "
                                "'independent_pharmacy', 'ltc_facility' or 'other'"
                            ),
                            "input": "wholesaler",
                        }
                    ]
                }
            }
        },
    },
}


@router.get(
    "/requirements/config",
    response_model=list[RequirementsConfigItem],
    responses=_REQUIREMENTS_RESPONSES,
)
@requires_any("access.send_invitation", "queue.view_own")
async def get_requirements_config(
    archetype: ArchetypeEnum, user: CurrentUser
) -> list[RequirementsConfigItem]:
    items = [item for item in load_requirements() if archetype in item.applies_to_archetypes]

    # Order: preselected items (in the archetype's default_requirements sequence)
    # first, then the remainder alphabetical by id. This matches the Figma Step 3
    # rendering order, where preselected items surface at the top of the list.
    default_sequence: list[str] = []
    for arch in load_archetypes():
        if arch.id == archetype:
            default_sequence = arch.default_requirements
            break

    order = {item_id: i for i, item_id in enumerate(default_sequence)}
    preselected = sorted(
        (it for it in items if it.id in order),
        key=lambda it: order[it.id],
    )
    remainder = sorted(
        (it for it in items if it.id not in order),
        key=lambda it: it.id,
    )
    return [it.model_copy(deep=True) for it in (*preselected, *remainder)]
