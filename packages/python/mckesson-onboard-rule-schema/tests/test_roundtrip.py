"""Round-trip and determinism: the same input always gives the same output."""

from __future__ import annotations

from pathlib import Path

import pytest
from rule_schema import parse_rule, write_rule

from .test_parser import BASE

SAMPLES = sorted((Path(__file__).parent / "samples").glob("*.md"))
TEXTS = {p.stem: p.read_text(encoding="utf-8") for p in SAMPLES}


@pytest.mark.parametrize("name", TEXTS)
def test_parse_write_parse_gives_the_same_rule(name: str) -> None:
    rule = parse_rule(TEXTS[name])
    assert parse_rule(write_rule(rule)) == rule


@pytest.mark.parametrize("name", TEXTS)
def test_writing_is_stable(name: str) -> None:
    once = write_rule(parse_rule(TEXTS[name]))
    twice = write_rule(parse_rule(once))
    assert once == twice


@pytest.mark.parametrize("name", TEXTS)
def test_the_same_input_always_gives_the_same_output(name: str) -> None:
    results = {parse_rule(TEXTS[name]).model_dump_json() for _ in range(25)}
    assert len(results) == 1


def test_different_spellings_of_the_same_rule_become_one_canonical_text() -> None:
    messy = (
        BASE.replace("\n", "\r\n")
        .replace("## Rule\r\n\r\n", "## Rule\r\n\r\n\r\n")
        .replace(
            "| Small clinic | No | $2,000,000 | automated |",
            "|  Small clinic|No |   $2,000,000|automated|",
        )
        .replace("| --- | --- | --- | --- |", "|:---|---|---:|---|")
    )
    assert write_rule(parse_rule(messy)) == write_rule(parse_rule(BASE))


def test_written_text_is_canonical_field_order_and_ends_with_one_newline() -> None:
    out = write_rule(parse_rule(BASE))
    assert out.startswith("---\nid: monitored-path\nname: Monitored path\nkind: decision rule\n")
    assert out.endswith("Threshold needs confirmation.\n") and not out.endswith("\n\n")


def test_every_sample_is_already_canonical() -> None:
    for name, text in TEXTS.items():
        assert write_rule(parse_rule(text)) == text, name
