"""The pure part of the portal settings (MK2-03-02): the built-in upload rules, and how a saved
set of content types turns into file extensions and names. The SQL is in ``itests/``."""

from __future__ import annotations

from mckesson_db.portal_settings import (
    DEFAULT_MAX_FILE_BYTES,
    DEFAULT_UPLOAD_SETTINGS,
    MAX_FILE_BYTES_CEILING,
    SUPPORTED_UPLOAD_TYPES,
    UploadSettings,
)


def test_the_built_in_rules_are_what_the_customer_api_had_in_code() -> None:
    assert DEFAULT_UPLOAD_SETTINGS.is_default
    assert DEFAULT_UPLOAD_SETTINGS.version_no == 0
    assert DEFAULT_UPLOAD_SETTINGS.max_file_bytes == DEFAULT_MAX_FILE_BYTES == 10_000_000
    assert DEFAULT_UPLOAD_SETTINGS.type_labels == ("PDF", "DOC", "DOCX", "PNG", "JPEG")
    assert DEFAULT_UPLOAD_SETTINGS.allowed_extensions == (
        ".pdf",
        ".doc",
        ".docx",
        ".png",
        ".jpg",
        ".jpeg",
    )


def test_the_ceiling_is_above_the_built_in_largest_file() -> None:
    assert DEFAULT_MAX_FILE_BYTES < MAX_FILE_BYTES_CEILING


def test_extensions_and_names_follow_only_the_allowed_types() -> None:
    saved = UploadSettings(
        version_no=2, max_file_bytes=1, allowed_content_types=("image/jpeg", "application/pdf")
    )
    # in the fixed order of SUPPORTED_UPLOAD_TYPES, whatever order they were saved in
    assert saved.type_labels == ("PDF", "JPEG")
    assert saved.allowed_extensions == (".pdf", ".jpg", ".jpeg")
    assert not saved.is_default


def test_an_unknown_saved_type_adds_no_extension() -> None:
    saved = UploadSettings(
        version_no=2, max_file_bytes=1, allowed_content_types=("application/x-something",)
    )
    assert saved.allowed_extensions == ()
    assert saved.type_labels == ()


def test_every_supported_type_has_a_name_and_an_extension() -> None:
    for content_type, (label, extensions) in SUPPORTED_UPLOAD_TYPES.items():
        assert label, content_type
        assert extensions, content_type
        assert all(e.startswith(".") and e == e.lower() for e in extensions)
