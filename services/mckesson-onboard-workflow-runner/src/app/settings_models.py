"""The shape of the intake settings and the document upload settings (MK2-03-02).

Pure Pydantic: no database, so the rules below are unit-tested on their own. The routes
(``routes/configurator_settings.py``) add the checks that need the database (does this data field
exist, does this document type exist).

An intake setting is the list of **steps** of the customer intake wizard. A step holds either
questions (each is a ``config.data_field``, by its key) or documents (each is a
``config.document_type``, by its key), never both. The customer API returns the saved steps as they
are, so a change here is a change of the contract: ``IntakeStepOut`` in ``shared_api`` follows it.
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
    label: str = Field(min_length=1, max_length=300)
    required: bool = False
    help_text: str | None = Field(default=None, min_length=1, max_length=1000)


class IntakeDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: str = Field(pattern=KEY, max_length=60)
    required: bool = True
    # shown instead of the document type's own name, when set
    label: str | None = Field(default=None, min_length=1, max_length=200)


class IntakeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=KEY, max_length=60)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=1000)
    kind: Literal["questions", "documents"]
    questions: list[IntakeQuestion] = Field(default_factory=list, max_length=MAX_ITEMS_PER_STEP)
    documents: list[IntakeDocument] = Field(default_factory=list, max_length=MAX_ITEMS_PER_STEP)

    @model_validator(mode="after")
    def _one_kind_of_content(self) -> IntakeStep:
        if self.kind == "questions":
            if not self.questions:
                raise ValueError("a questions step needs at least one question")
            if self.documents:
                raise ValueError("a questions step cannot hold documents")
        else:
            if not self.documents:
                raise ValueError("a documents step needs at least one document")
            if self.questions:
                raise ValueError("a documents step cannot hold questions")
        return self


class IntakeSettingsIn(BaseModel):
    """What an administrator saves for one customer type: the whole list of steps."""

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
        documents = self.referenced_documents()
        if len(documents) != len(set(documents)):
            raise ValueError("a document can be asked for in one step only")
        return self

    def referenced_fields(self) -> list[str]:
        return [q.field_key for s in self.steps for q in s.questions]

    def referenced_documents(self) -> list[str]:
        return [d.document_type for s in self.steps for d in s.documents]

    def steps_json(self) -> list[dict[str, Any]]:
        """The steps as they are stored (JSON types only, in the order saved)."""
        return [s.model_dump(mode="json") for s in self.steps]


class UploadSettingsIn(BaseModel):
    """What an administrator saves for uploaded documents."""

    model_config = ConfigDict(extra="forbid")

    max_file_bytes: int = Field(ge=1, le=MAX_FILE_BYTES_CEILING)
    allowed_content_types: list[str] = Field(min_length=1, max_length=len(SUPPORTED_UPLOAD_TYPES))

    @model_validator(mode="after")
    def _known_and_unique(self) -> UploadSettingsIn:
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


class UploadSettingsOut(BaseModel):
    version_no: int
    max_file_bytes: int
    allowed_content_types: list[str]
    allowed_extensions: list[str]
    is_default: bool  # True when nothing was ever saved and the built-in values apply


class UploadSaved(BaseModel):
    version_no: int
    created: bool
