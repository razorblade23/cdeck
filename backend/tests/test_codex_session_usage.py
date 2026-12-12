"""A Codex Session's context use, read from the conversation file at each hook event, to what the
Session host lists; and the reading of the file itself.
"""

import json
from pathlib import Path

import pytest
from hook_events import Session, codex_event, codex_prompt_submitted, codex_turn_ended
from tmux_server import Tmux, project_dir

from cdeck.agents import reporting
from cdeck.agents.codex import session_hook

# The last `token_count` of a conversation file Codex 0.174 wrote, as the prototype recorded it.
TOKEN_COUNT = {
    "timestamp": "2026-12-11T14:06:31.517Z",
    "ordinal": 16,
    "type": "event_msg",
    "payload": {
        "type": "token_count",
        "info": {
            "total_token_usage": {"total_tokens": 99999},
            "last_token_usage": {
                "input_tokens": 17936,
                "cached_input_tokens": 11264,
                "cache_write_input_tokens": 0,
                "output_tokens": 5,
                "reasoning_output_tokens": 0,
                "total_tokens": 25840,
            },
            "last_usage_includes_reasoning": True,
            "model_context_window": 258400,
        },
        "rate_limits": {"primary": {"used_percent": 0.0, "resets_at": 1797015990}},
    },
}
OTHER = {"timestamp": "t", "type": "event_msg", "payload": {"type": "agent_message"}}


def write(path: Path, *lines: object) -> Path:
    path.write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines))
    return path


def with_total(total: int) -> dict:
    last = {**TOKEN_COUNT["payload"]["info"]["last_token_usage"], "total_tokens": total}
    info = {**TOKEN_COUNT["payload"]["info"], "last_token_usage": last}
    return {**TOKEN_COUNT, "payload": {**TOKEN_COUNT["payload"], "info": info}}


@pytest.fixture
def codex(tmux: Tmux, tmp_path: Path) -> Session:
    return Session(tmux, project_dir(tmp_path), codex=True)


def at(path: Path, event: dict) -> dict:
    return {**event, "transcript_path": str(path)}


def test_an_event_records_the_context_use_and_the_model(codex: Session, tmp_path: Path) -> None:
    file = write(tmp_path / "rollout.jsonl", OTHER, TOKEN_COUNT, OTHER)

    codex.report(at(file, codex_prompt_submitted()))

    usage = codex.listed().usage
    assert usage is not None
    assert (usage.context_percentage, usage.model) == (10, "gpt-6")
    assert usage.five_hour is not None and usage.five_hour.used_percentage == 0
    assert usage.seven_day is None  # the file gave only the primary window


def test_the_figure_is_the_last_call_over_the_window_not_the_running_total(
    codex: Session, tmp_path: Path
) -> None:
    file = write(tmp_path / "rollout.jsonl", with_total(100000), with_total(129200), OTHER)

    codex.report(at(file, codex_turn_ended()))

    assert codex.listed().usage.context_percentage == 50  # type: ignore[union-attr]


def test_the_figure_changes_only_at_the_next_event(codex: Session, tmp_path: Path) -> None:
    file = write(tmp_path / "rollout.jsonl", with_total(25840))
    codex.report(at(file, codex_prompt_submitted()))
    with file.open("a") as f:
        f.write(json.dumps(with_total(129200)) + "\n")
    assert codex.listed().usage.context_percentage == 10  # type: ignore[union-attr]

    codex.report(at(file, codex_turn_ended()))

    assert codex.listed().usage.context_percentage == 50  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "contents",
    [
        None,  # no file
        "",
        "not json\n",
        '{"payload":{"type":"token_count"}}\n',
        '{"payload":{"type":"token_count","info":null}}\n',
        '{"payload":{"type":"token_count","info":{"model_context_window":0,'
        '"last_token_usage":{"total_tokens":5}}}}\n',
        '{"type":"token_count" broken\n',
    ],
)
def test_a_file_that_gives_no_figure_leaves_the_usage_as_it_was(
    codex: Session, tmp_path: Path, contents: str | None
) -> None:
    good = write(tmp_path / "good.jsonl", TOKEN_COUNT)
    codex.report(at(good, codex_prompt_submitted()))
    before = codex.listed().usage
    path = tmp_path / "bad.jsonl"
    if contents is not None:
        path.write_text(contents)

    codex.report(at(path, codex_turn_ended()))

    assert codex.listed().usage == before


def test_a_session_with_no_figure_has_no_usage(codex: Session, tmp_path: Path) -> None:
    codex.report(at(tmp_path / "missing.jsonl", codex_prompt_submitted()))

    assert codex.listed().usage is None
    assert codex.state() == "working"


def test_the_last_token_count_is_found_past_long_lines_at_the_end(tmp_path: Path) -> None:
    long = {"type": "response_item", "payload": {"text": "x" * 300_000}}
    file = write(tmp_path / "r.jsonl", TOKEN_COUNT, long, long)

    found = session_hook.last_token_count(str(file))

    assert found == TOKEN_COUNT["payload"]


def test_a_file_too_big_to_read_whole_is_read_at_its_end_only(tmp_path: Path) -> None:
    filler = {"type": "response_item", "payload": {"text": "x" * 100_000}}
    file = write(tmp_path / "r.jsonl", with_total(1), *[filler] * 100, with_total(2))

    found = session_hook.last_token_count(str(file))

    assert found is not None
    assert found["info"]["last_token_usage"]["total_tokens"] == 2


def test_a_token_count_beyond_the_reach_is_not_found(tmp_path: Path) -> None:
    filler = {"type": "response_item", "payload": {"text": "x" * 100_000}}
    file = write(tmp_path / "r.jsonl", TOKEN_COUNT, *[filler] * 100)

    assert session_hook.last_token_count(str(file)) is None


def test_a_directory_or_a_missing_path_gives_none(tmp_path: Path) -> None:
    assert session_hook.last_token_count(str(tmp_path)) is None
    assert session_hook.last_token_count(None) is None
    assert session_hook.last_token_count(str(tmp_path / "nope")) is None


def with_limits(**windows: object) -> dict:
    payload = {**TOKEN_COUNT["payload"], "rate_limits": windows}
    return {**TOKEN_COUNT, "payload": payload}


def test_the_limit_windows_already_recorded_stay_where_the_file_gives_none(tmp_path: Path) -> None:
    limit = reporting.LimitRecord(used=3, resets_at=2e9, reported_at=1e9)
    before = reporting.UsageRecord(context=1, five_hour=limit, seven_day=None, model="m")
    file = write(tmp_path / "r.jsonl", with_limits())

    after = session_hook.usage_after(before, at(file, codex_event("Stop")))

    assert after == {**before, "context": 10, "model": "gpt-6"}


def test_both_windows_are_recorded_from_primary_and_secondary(tmp_path: Path) -> None:
    file = write(
        tmp_path / "r.jsonl",
        with_limits(
            primary={"used_percent": 12.4, "window_minutes": 300, "resets_at": 1797015990},
            secondary={"used_percent": 61.6, "window_minutes": 10080, "resets_at": 1797500000},
        ),
    )

    after = session_hook.usage_after(None, at(file, codex_event("Stop")), now=1.5e9)

    assert after is not None
    assert after["five_hour"] == {"used": 12, "resets_at": 1797015990, "reported_at": 1.5e9}
    assert after["seven_day"] == {"used": 62, "resets_at": 1797500000, "reported_at": 1.5e9}


def test_a_repeated_window_keeps_when_it_was_first_reported(tmp_path: Path) -> None:
    primary = {"used_percent": 12, "resets_at": 1797015990}
    file = write(tmp_path / "r.jsonl", with_limits(primary=primary))
    first = session_hook.usage_after(None, at(file, codex_event("Stop")), now=1.0e9)

    again = session_hook.usage_after(first, at(file, codex_event("Stop")), now=1.1e9)

    assert again is None  # nothing changed, so nothing to record


def test_a_limit_without_a_reset_time_or_percent_is_left_out(tmp_path: Path) -> None:
    file = write(
        tmp_path / "r.jsonl",
        with_limits(primary={"used_percent": 12}, secondary={"resets_at": 1797500000}),
    )

    after = session_hook.usage_after(None, at(file, codex_event("Stop")))

    assert after is not None
    assert (after["five_hour"], after["seven_day"]) == (None, None)


def test_an_event_records_both_windows_on_the_session(codex: Session, tmp_path: Path) -> None:
    file = write(
        tmp_path / "r.jsonl",
        with_limits(
            primary={"used_percent": 40, "resets_at": 4102444800},
            secondary={"used_percent": 7, "resets_at": 4102444900},
        ),
    )

    codex.report(at(file, codex_prompt_submitted()))

    usage = codex.listed().usage
    assert usage is not None
    assert (usage.five_hour.used_percentage, usage.seven_day.used_percentage) == (40, 7)
