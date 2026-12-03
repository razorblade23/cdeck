"""The model a Session reports, from Claude Code's status line report to the usage record."""

import json

import pytest

from cdeck.agents import reporting
from cdeck.agents.claude_code import session_status_line as status_line

NOW = 1_900_000_000.0
USED = {"input_tokens": 5}


def record(model: str | None = None) -> reporting.UsageRecord:
    return reporting.UsageRecord(context=None, five_hour=None, seven_day=None, model=model)


def after(data: dict, before: reporting.UsageRecord | None = None) -> reporting.UsageRecord:
    return status_line.record_after(before, data, NOW)


def test_the_display_name_is_recorded() -> None:
    data = {"model": {"id": "claude-opus-4-1", "display_name": "Opus 4.1"}}

    assert after(data)["model"] == "Opus 4.1"


def test_the_id_stands_in_for_a_missing_display_name() -> None:
    assert after({"model": {"id": "claude-opus-4-1"}})["model"] == "claude-opus-4-1"
    assert after({"model": {"id": "x", "display_name": ""}})["model"] == "x"


@pytest.mark.parametrize(
    "model", [None, "Opus", [], {}, {"display_name": 3}, {"display_name": "a" * 500}]
)
def test_a_report_without_a_sensible_model_records_none(model: object) -> None:
    assert after({"model": model})["model"] is None


def test_each_report_replaces_the_model() -> None:
    assert after({}, record("Opus 4.1"))["model"] is None
    assert after({"model": {"display_name": "Sonnet"}}, record("Opus 4.1"))["model"] == "Sonnet"


def test_a_record_with_a_model_round_trips() -> None:
    original = record("Opus 4.1")

    assert reporting.decode_usage(reporting.encode_usage(original)) == original


def test_an_encoded_record_holds_no_space_even_if_the_model_name_does() -> None:
    encoded = reporting.encode_usage(record("Opus 4.1"))

    assert " " not in encoded
    assert reporting.decode_usage(encoded) == record("Opus 4.1")


def test_a_record_of_an_older_version_decodes_without_a_model() -> None:
    old = json.dumps({"context": 8, "five_hour": None, "seven_day": None})

    assert reporting.decode_usage(old) == {**record(), "context": 8}


def test_a_nonsense_model_in_a_record_is_dropped() -> None:
    value = json.dumps({"context": 8, "model": 5})

    decoded = reporting.decode_usage(value)

    assert decoded is not None and decoded["model"] is None
