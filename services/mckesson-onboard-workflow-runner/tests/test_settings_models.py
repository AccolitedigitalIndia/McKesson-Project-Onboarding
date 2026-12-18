"""The shape of the intake settings and the document upload settings an administrator saves
(MK2-03-02). Pure Pydantic, so the rules are checked here with no database; that a data field or a
document type really exists is checked by the route (``itests/test_portal_settings.py``)."""

from __future__ import annotations

from typing import Any

import pytest
from mckesson_db.portal_settings import MAX_FILE_BYTES_CEILING, SUPPORTED_UPLOAD_TYPES
from pydantic import ValidationError

from app.settings_models import IntakeSettingsIn, UploadSettingsIn


def questions_step(key: str = "business_info", *fields: str) -> dict[str, Any]:
    return {
        "key": key,
        "title": "Business information",
        "kind": "questions",
        "questions": [
            {"field_key": f, "label": f.replace("_", " ")} for f in (fields or ("legal_name",))
        ],
    }


def documents_step(key: str = "licences", *types: str) -> dict[str, Any]:
    return {
        "key": key,
        "title": "Licences",
        "kind": "documents",
        "documents": [{"document_type": t} for t in (types or ("state_license_copy",))],
    }


# ------------------------------------------------------------------------------ intake settings
def test_a_valid_set_of_steps_is_accepted_and_stored_as_json() -> None:
    body = IntakeSettingsIn.model_validate(
        {"steps": [questions_step("business_info", "legal_name", "dea_number"), documents_step()]}
    )
    assert body.referenced_fields() == ["legal_name", "dea_number"]
    assert body.referenced_documents() == ["state_license_copy"]
    stored = body.steps_json()
    assert [s["key"] for s in stored] == ["business_info", "licences"]
    # defaults are written out, so what is stored is the whole answer
    assert stored[0]["questions"][0] == {
        "field_key": "legal_name",
        "label": "legal name",
        "required": False,
        "help_text": None,
    }
    assert stored[1]["documents"][0]["required"] is True


def test_the_order_of_the_steps_is_kept() -> None:
    body = IntakeSettingsIn.model_validate(
        {"steps": [documents_step("z_last"), questions_step("a_first")]}
    )
    assert [s["key"] for s in body.steps_json()] == ["z_last", "a_first"]


@pytest.mark.parametrize(
    "steps",
    [
        [],  # at least one step
        [questions_step("same"), documents_step("same")],  # step keys are unique
        [questions_step("a", "legal_name"), questions_step("b", "legal_name")],  # asked once
        [documents_step("a", "w_9"), documents_step("b", "w_9")],  # asked for once
        [questions_step("Has Capitals")],  # keys are lower_snake
        [{**questions_step(), "questions": []}],  # a questions step needs questions
        [{**questions_step(), "documents": [{"document_type": "w_9"}]}],  # and no documents
        [{**documents_step(), "documents": []}],  # a documents step needs documents
        [{**documents_step(), "questions": [{"field_key": "x", "label": "x"}]}],  # and no questions
        [{**questions_step(), "kind": "essay"}],  # kind is one of two
        [{**questions_step(), "surprise": True}],  # nothing unknown is stored
    ],
)
def test_steps_that_would_break_the_wizard_are_refused(steps: list[dict[str, Any]]) -> None:
    with pytest.raises(ValidationError):
        IntakeSettingsIn.model_validate({"steps": steps})


def test_there_is_a_limit_on_how_many_steps() -> None:
    steps = [questions_step(f"step_{i}", f"field_{i}") for i in range(21)]
    with pytest.raises(ValidationError):
        IntakeSettingsIn.model_validate({"steps": steps})


# ------------------------------------------------------------------------------- upload settings
def test_valid_upload_settings_are_accepted() -> None:
    body = UploadSettingsIn.model_validate(
        {"max_file_bytes": 5_000_000, "allowed_content_types": ["application/pdf", "image/png"]}
    )
    assert body.max_file_bytes == 5_000_000


def test_every_supported_type_can_be_allowed() -> None:
    body = UploadSettingsIn.model_validate(
        {"max_file_bytes": 1, "allowed_content_types": list(SUPPORTED_UPLOAD_TYPES)}
    )
    assert len(body.allowed_content_types) == len(SUPPORTED_UPLOAD_TYPES)


@pytest.mark.parametrize(
    "body",
    [
        {"max_file_bytes": 0, "allowed_content_types": ["application/pdf"]},
        {"max_file_bytes": -5, "allowed_content_types": ["application/pdf"]},
        {
            "max_file_bytes": MAX_FILE_BYTES_CEILING + 1,
            "allowed_content_types": ["application/pdf"],
        },
        {"max_file_bytes": 1_000, "allowed_content_types": []},
        {"max_file_bytes": 1_000, "allowed_content_types": ["application/x-msdownload"]},
        {"max_file_bytes": 1_000, "allowed_content_types": ["application/pdf", "application/pdf"]},
        {"max_file_bytes": 1_000},
        {"allowed_content_types": ["application/pdf"]},
        {"max_file_bytes": 1_000, "allowed_content_types": ["application/pdf"], "extra": 1},
    ],
)
def test_upload_settings_that_cannot_be_enforced_are_refused(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        UploadSettingsIn.model_validate(body)


def test_the_ceiling_itself_is_allowed() -> None:
    UploadSettingsIn.model_validate(
        {"max_file_bytes": MAX_FILE_BYTES_CEILING, "allowed_content_types": ["application/pdf"]}
    )
