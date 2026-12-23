"""The shape of the intake settings and the document rules (MK2-03-02).

Pure Pydantic: no database, so the rules below are unit-tested on their own. The routes
(``routes/configurator_settings.py``) add the checks that need the database (does this data field
exist, does this document type exist).

An intake setting is the list of **pages** of the customer intake wizard (``config.wizard_step``).
A page asks questions (each is a ``config.data_field``, by its key) or shows documents. A documents
page holds no document of its own: the documents come from the customer type's document
requirements (``config.document_requirement``). The customer API returns the pages as they are, so a
change here is a change of the contract: ``IntakeStepOut`` in ``shared_api`` follows it.

A document rule is saved **per document type** (``config.document_type_version``): the largest file
and the content types allowed for that type.
"""

from __future__ import annotations

from typing import Any, Literal

from mckesson_db.portal_settings import MAX_FILE_BYTES_CEILING, SUPPORTED_UPLOAD_TYPES
from pydantic import BaseModel, ConfigDict, Field, model_validator

KEY = r"^[a-z0-9_]+$"
MAX_STEPS = 20
MAX_ITEMS_PER_STEP = 50


class IntakeQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_key: str = Field(pattern=KEY, max_length=60)
    required: bool = False


class IntakeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=KEY, max_length=60)
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["questions", "documents"]
    questions: list[IntakeQuestion] = Field(default_factory=list, max_length=MAX_ITEMS_PER_STEP)

    @model_validator(mode="after")
    def _one_kind_of_content(self) -> IntakeStep:
        if self.kind == "questions" and not self.questions:
            raise ValueError("a questions step needs at least one question")
        if self.kind == "documents" and self.questions:
            raise ValueError(
                "a documents step holds no questions: its documents are the customer type's "
                "document requirements"
            )
        return self


class IntakeSettingsIn(BaseModel):
    """What an administrator saves for one customer type: the whole list of pages."""

    model_config = ConfigDict(extra="forbid")

    steps: list[IntakeStep] = Field(min_length=1, max_length=MAX_STEPS)

    @model_validator(mode="after")
    def _no_repeats(self) -> IntakeSettingsIn:
        keys = [s.key for s in self.steps]
        if len(keys) != len(set(keys)):
            raise ValueError("step keys must be unique")
        fields = self.referenced_fields()
        if len(fields) != len(set(fields)):
            raise ValueError("a question can be asked in one step only")
        return self

    def referenced_fields(self) -> list[str]:
        return [q.field_key for s in self.steps for q in s.questions]

    def steps_json(self) -> list[dict[str, Any]]:
        """The pages as the store takes them (JSON types only, in the order saved)."""
        return [s.model_dump(mode="json") for s in self.steps]


class DocumentRuleIn(BaseModel):
    """What an administrator saves as the rule of one document type."""

    model_config = ConfigDict(extra="forbid")

    max_file_bytes: int = Field(ge=1, le=MAX_FILE_BYTES_CEILING)
    allowed_content_types: list[str] = Field(min_length=1, max_length=len(SUPPORTED_UPLOAD_TYPES))

    @model_validator(mode="after")
    def _known_and_unique(self) -> DocumentRuleIn:
        unknown = [t for t in self.allowed_content_types if t not in SUPPORTED_UPLOAD_TYPES]
        if unknown:
            raise ValueError(
                f"not a supported content type: {unknown[0]} "
                f"(choose from {', '.join(SUPPORTED_UPLOAD_TYPES)})"
            )
        if len(self.allowed_content_types) != len(set(self.allowed_content_types)):
            raise ValueError("a content type can be listed once only")
        return self


class IntakeSettingsOut(BaseModel):
    customer_type: str
    version_no: int
    steps: list[dict[str, Any]]


class IntakeSaved(BaseModel):
    customer_type: str
    version_no: int
    created: bool  # True for the first version of this customer type


class DocumentRuleOut(BaseModel):
    document_type: str
    name: str
    version_no: int
    status: str
    max_file_bytes: int
    allowed_content_types: list[str]
    allowed_extensions: list[str]


class DocumentRuleList(BaseModel):
    """The published rule of every document type that has one."""

    document_types: list[DocumentRuleOut]


class DocumentRuleVersions(BaseModel):
    """Every version of one document type's rule, newest first."""

    document_type: str
    versions: list[DocumentRuleOut]


class RuleDraftSaved(BaseModel):
    document_type: str
    version_no: int
    status: Literal["draft"] = "draft"


class RulePublished(BaseModel):
    document_type: str
    version_no: int
    status: Literal["published"] = "published"
