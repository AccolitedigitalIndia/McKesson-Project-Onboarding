import json
from datetime import UTC, datetime

import fingerprint
import ledger
import pytest
from ledger import LedgerError, list_entries, lookup, record

FP_A = "sha256:" + "a" * 64
FP_B = "sha256:" + "b" * 64
V1 = "2026-12-10.1"
V2 = "2027-01-15.1"
PAN_NUMBER = "ABCDE1234F"
HOLDER_NAME = "Amit Patel"


def test_lookup_miss_on_an_empty_ledger(tmp_path):
    result = lookup(tmp_path, FP_A, V1)
    assert result == {
        "hit": False,
        "match": None,
        "catalog_current": False,
        "reuse_type": False,
        "entry": None,
        "damaged_lines": [],
    }


def test_record_then_lookup_hit(tmp_path):
    record(tmp_path, FP_A, "valid", V1, "voided_check", PAN_NUMBER)
    result = lookup(tmp_path, FP_A, V1)
    assert result["hit"] is True
    assert result["match"] == "fingerprint"
    assert result["reuse_type"] is True
    assert result["entry"]["detected_type"] == "voided_check"
    assert result["entry"]["last_verdict"] == "valid"


def test_lookup_miss_for_another_file(tmp_path):
    record(tmp_path, FP_A, "valid", V1, "voided_check")
    assert lookup(tmp_path, FP_B, V1)["hit"] is False


def test_same_document_under_a_new_fingerprint_is_found_by_identity_key(tmp_path):
    record(tmp_path, FP_A, "valid", V1, "voided_check", PAN_NUMBER)
    # A new scan: other bytes, same number (spacing and case differ).
    result = lookup(tmp_path, FP_B, V1, "voided_check", "abcde 1234 f")
    assert result["hit"] is True
    assert result["match"] == "identity_key"
    # A new scan must be read again: the stored type is not reused.
    assert result["reuse_type"] is False


def test_identity_key_does_not_match_another_type_or_number(tmp_path):
    record(tmp_path, FP_A, "valid", V1, "voided_check", PAN_NUMBER)
    assert lookup(tmp_path, FP_B, V1, "credit_agreement", PAN_NUMBER)["hit"] is False
    assert lookup(tmp_path, FP_B, V1, "voided_check", "ZZZZZ9999Z")["hit"] is False


def test_catalog_version_change_means_no_reuse(tmp_path):
    record(tmp_path, FP_A, "valid", V1, "voided_check")
    result = lookup(tmp_path, FP_A, V2)
    assert result["hit"] is True
    assert result["catalog_current"] is False
    assert result["reuse_type"] is False


def test_an_earlier_needs_review_is_never_reused(tmp_path):
    record(tmp_path, FP_A, "needs_review", V1, "voided_check")
    result = lookup(tmp_path, FP_A, V1)
    assert result["hit"] is True
    assert result["reuse_type"] is False


def test_needs_review_can_be_recorded_without_a_type(tmp_path):
    entry = record(tmp_path, FP_A, "needs_review", V1)
    assert entry["detected_type"] is None
    assert lookup(tmp_path, FP_A, V1)["reuse_type"] is False


def test_the_newest_entry_wins(tmp_path):
    record(tmp_path, FP_A, "valid", V1, "bank_letter", time_facts={"expiry_date": "2026-12-31"})
    later = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
    record(
        tmp_path,
        FP_A,
        "invalid",
        V1,
        "bank_letter",
        time_facts={"expiry_date": "2026-12-31"},
        now=later,
    )
    entry = lookup(tmp_path, FP_A, V1)["entry"]
    assert entry["last_verdict"] == "invalid"
    assert entry["validated_at"] == "2027-01-05T09:00:00Z"
    listed = list_entries(tmp_path)["entries"]
    assert len(listed) == 1
    assert listed[0]["last_verdict"] == "invalid"


def test_time_facts_are_kept(tmp_path):
    record(
        tmp_path,
        FP_A,
        "valid",
        V1,
        "business_bank_statement",
        time_facts={"period_start": "2026-11-01", "period_end": "2026-11-30"},
    )
    assert lookup(tmp_path, FP_A, V1)["entry"]["time_facts"] == {
        "period_start": "2026-11-01",
        "period_end": "2026-11-30",
    }


def test_a_damaged_line_is_skipped_and_reported(tmp_path):
    record(tmp_path, FP_A, "valid", V1, "voided_check")
    path = tmp_path / ledger.LEDGER_NAME
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("{not json\n")
        handle.write('{"fingerprint": "sha256:x"}\n')  # JSON, but not an entry
    record(tmp_path, FP_B, "invalid", V1, "business_bank_statement")

    result = lookup(tmp_path, FP_B, V1)
    assert result["hit"] is True
    assert result["damaged_lines"] == [2, 3]
    assert lookup(tmp_path, FP_A, V1)["hit"] is True
    assert list_entries(tmp_path)["damaged_lines"] == [2, 3]


def test_no_ledger_line_holds_a_name_or_a_document_number_in_clear(tmp_path):
    record(
        tmp_path,
        FP_A,
        "valid",
        V1,
        "voided_check",
        PAN_NUMBER,
        time_facts={"issue_date": "2019-04-02"},
    )
    record(tmp_path, FP_B, "invalid", V1, "bank_letter", "BP1234563")
    text = (tmp_path / ledger.LEDGER_NAME).read_text(encoding="utf-8")
    for secret in (PAN_NUMBER, PAN_NUMBER.lower(), "BP1234563", HOLDER_NAME, "Patel"):
        assert secret not in text
    for line in text.splitlines():
        entry = json.loads(line)
        # Only the fields of plan section 3: nothing free-text can be stored.
        assert set(entry) == set(ledger.ENTRY_FIELDS)
        assert set(entry["time_facts"]) <= set(ledger.TIME_FACT_FIELDS)
        assert entry["identity_key"].startswith("hmac-sha256:")


def test_identity_key_is_salted_per_ledger(tmp_path):
    one = ledger.identity_key(tmp_path / "one", "voided_check", PAN_NUMBER)
    two = ledger.identity_key(tmp_path / "two", "voided_check", PAN_NUMBER)
    assert one != two
    assert one == ledger.identity_key(tmp_path / "one", "voided_check", PAN_NUMBER)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"fingerprint": "abc", "verdict": "valid", "doc_type": "voided_check"},
        {"fingerprint": FP_A, "verdict": "approved", "doc_type": "voided_check"},
        {"fingerprint": FP_A, "verdict": "valid", "doc_type": None},
        {"fingerprint": FP_A, "verdict": "valid", "doc_type": "Bank letter of Amit Patel"},
        {
            "fingerprint": FP_A,
            "verdict": "valid",
            "doc_type": "voided_check",
            "time_facts": {"expiry_date": "31 Dec 2026"},
        },
    ],
)
def test_bad_input_is_refused_and_nothing_is_written(tmp_path, kwargs):
    with pytest.raises(LedgerError):
        record(tmp_path, catalog_version=V1, **kwargs)
    assert not (tmp_path / ledger.LEDGER_NAME).exists()


def test_catalog_version_is_read_from_the_catalog():
    version = ledger.read_catalog_version()
    assert version
    assert " " not in version


def test_cli_record_lookup_list(tmp_path, capsys):
    base = ["--ledger-dir", str(tmp_path), "--catalog-version", V1]
    assert (
        ledger.main(
            [
                *base,
                "record",
                "--fingerprint",
                FP_A,
                "--verdict",
                "valid",
                "--type",
                "voided_check",
                "--document-number",
                PAN_NUMBER,
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert ledger.main([*base, "lookup", "--fingerprint", FP_A]) == 0
    assert json.loads(capsys.readouterr().out)["reuse_type"] is True
    assert ledger.main([*base, "list"]) == 0
    assert len(json.loads(capsys.readouterr().out)["entries"]) == 1
    assert ledger.main([*base, "lookup", "--fingerprint", "nope"]) == 2


def test_fingerprint_is_stable_and_depends_on_the_bytes(tmp_path, capsys):
    one, two = tmp_path / "one.pdf", tmp_path / "two.pdf"
    one.write_bytes(b"synthetic document")
    two.write_bytes(b"synthetic document.")
    first = fingerprint.fingerprint_file(one)
    assert (
        first
        == fingerprint.fingerprint_file(one)
        == fingerprint.fingerprint_bytes(b"synthetic document")
    )
    assert first != fingerprint.fingerprint_file(two)
    assert first.startswith("sha256:") and len(first) == 71

    assert fingerprint.main([str(one), str(tmp_path / "missing.pdf")]) == 1
    files = json.loads(capsys.readouterr().out)["files"]
    assert files[0]["fingerprint"] == first
    assert "error" in files[1]


def test_invalid_look_alike_can_be_recorded_without_a_type(tmp_path):
    entry = ledger.record(tmp_path, FP_A, "invalid", V1)
    assert entry["detected_type"] is None
    assert ledger.lookup(tmp_path, FP_A, V1)["reuse_type"] is False
    with pytest.raises(ledger.LedgerError):
        ledger.record(tmp_path, FP_A, "valid", V1)


def test_non_utf8_bytes_in_the_ledger_are_a_damaged_line_not_a_crash(tmp_path):
    ledger.record(tmp_path, FP_A, "valid", V1, "voided_check")
    with open(tmp_path / ledger.LEDGER_NAME, "ab") as handle:
        handle.write(b'{"fingerprint": "\xff\xfe\n')
    out = ledger.list_entries(tmp_path)
    assert len(out["entries"]) == 1
    assert out["damaged_lines"] == [2]


def test_a_corrupt_salt_is_a_ledger_error(tmp_path):
    (tmp_path / ledger.SALT_NAME).write_text("not-hex", encoding="ascii")
    with pytest.raises(ledger.LedgerError):
        ledger.identity_key(tmp_path, "voided_check", "123")
