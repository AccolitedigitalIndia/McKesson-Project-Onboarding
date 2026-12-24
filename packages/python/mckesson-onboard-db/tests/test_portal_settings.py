"""The pure part of the portal settings (MK2-03-02): the rule regular expression and how a document
rule turns into allowed types, extensions and names. The SQL is in ``itests/``."""

from __future__ import annotations

import pytest
from mckesson_db.portal_settings import (
    DEFAULT_MAX_FILE_BYTES,
    MAX_FILE_BYTES_CEILING,
    SUPPORTED_UPLOAD_TYPES,
    DocumentRule,
    RuleError,
    rule_regex,
)


def _rule(*types: str, max_bytes: int = 1) -> DocumentRule:
    return DocumentRule(
        type_key="w_9",
        name="W-9",
        version_no=2,
        max_file_bytes=max_bytes,
        content_type_rule=rule_regex(types),
    )


def test_the_default_largest_file_is_what_the_customer_api_had_in_code() -> None:
    assert DEFAULT_MAX_FILE_BYTES == 10_000_000


def test_the_ceiling_is_above_the_default_largest_file() -> None:
    assert DEFAULT_MAX_FILE_BYTES < MAX_FILE_BYTES_CEILING


def test_the_rule_regex_accepts_exactly_the_listed_types() -> None:
    rule = _rule("application/pdf", "image/png")
    assert rule.allows("application/pdf")
    assert rule.allows("image/png")
    assert not rule.allows("image/jpeg")
    assert not rule.allows("application/pdf2")  # the whole value must match
    assert not rule.allows("xapplication/pdf")


def test_the_dots_of_a_content_type_are_not_wildcards() -> None:
    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    rule = _rule(docx)
    assert rule.allows(docx)
    assert not rule.allows(
        docx.replace("openxmlformats-officedocument.", "openxmlformats-officedocumentX")
    )


def test_extensions_and_names_follow_only_the_allowed_types() -> None:
    rule = _rule("image/jpeg", "application/pdf")
    # in the fixed order of SUPPORTED_UPLOAD_TYPES, whatever order the rule was saved in
    assert rule.allowed_content_types == ("application/pdf", "image/jpeg")
    assert rule.type_labels == ("PDF", "JPEG")
    assert rule.allowed_extensions == (".pdf", ".jpg", ".jpeg")


def test_a_type_that_is_not_supported_adds_no_extension() -> None:
    rule = _rule("application/x-something")
    assert rule.allows("application/x-something")
    assert rule.allowed_content_types == ()
    assert rule.allowed_extensions == ()
    assert rule.type_labels == ()


def test_a_broken_stored_rule_allows_nothing() -> None:
    rule = DocumentRule("w_9", "W-9", 1, 1, "^(unclosed")
    assert not rule.allows("application/pdf")
    assert rule.allowed_content_types == ()


def test_every_supported_type_has_a_name_and_an_extension() -> None:
    for content_type, (label, extensions) in SUPPORTED_UPLOAD_TYPES.items():
        assert label, content_type
        assert extensions, content_type
        assert all(e.startswith(".") and e == e.lower() for e in extensions)


def test_a_rule_error_names_why() -> None:
    with pytest.raises(RuleError) as caught:
        raise RuleError("rule_not_found", "No such version")
    assert caught.value.code == "rule_not_found"
