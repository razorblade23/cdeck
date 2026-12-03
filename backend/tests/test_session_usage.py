"""Context use and the plan limits, from the status line command a Session is launched with to
what the Session host reports.

The stand-in `claude` runs the command it was given through `--settings`, fed with data like what
Claude Code pipes to a status line, in a real tmux on a private socket.
"""

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from hook_events import SILENT_SUCCESS, Session, prompt_submitted, session_start
from tmux_server import Tmux, new

from cdeck.session_host import Usage

FIVE_HOURS_ON = 1_900_000_000
A_WEEK_ON = 1_900_500_000
NOT_YET_USED = {
    "input_tokens": 0,
    "output_tokens": 0,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}
USED = {**NOT_YET_USED, "input_tokens": 8500, "output_tokens": 1200}


def limit(percentage: object, resets_at: object = FIVE_HOURS_ON) -> dict[str, object]:
    return {"used_percentage": percentage, "resets_at": resets_at}


def reported(context: object = 8, usage: object = USED, **limits: object) -> dict[str, Any]:
    """What Claude Code gives a status line, as far as cdeck reads it."""
    data: dict[str, Any] = {
        "session_id": "abc",
        "context_window": {"used_percentage": context, "current_usage": usage},
    }
    if limits:
        data["rate_limits"] = limits
    return data


def usage_of(session: Session) -> Usage | None:
    return session.listed().usage


def figures(usage: Usage | None) -> tuple[int | None, int | None, int | None]:
    """The percentages: context, 5-hour and week."""
    assert usage is not None
    return (
        usage.context_percentage,
        None if usage.five_hour is None else usage.five_hour.used_percentage,
        None if usage.seven_day is None else usage.seven_day.used_percentage,
    )


def test_a_session_whose_status_line_has_not_run_has_no_usage(session: Session) -> None:
    assert usage_of(session) is None


def test_a_report_is_recorded_on_the_session(session: Session) -> None:
    before = datetime.now(UTC)

    outcome = session.status_line(
        reported(8, five_hour=limit(23.5), seven_day=limit(41, A_WEEK_ON))
    )

    assert outcome == SILENT_SUCCESS  # the user has no status line of their own
    usage = usage_of(session)
    assert usage is not None and usage.five_hour is not None and usage.seven_day is not None
    assert figures(usage) == (8, 24, 41)
    assert usage.five_hour.resets_at == datetime.fromtimestamp(FIVE_HOURS_ON, UTC)
    assert usage.seven_day.resets_at == datetime.fromtimestamp(A_WEEK_ON, UTC)
    assert before <= usage.five_hour.reported_at <= datetime.now(UTC)


def test_usage_is_found_again_by_a_new_host(session: Session, tmux: Tmux) -> None:
    session.status_line(reported(8, five_hour=limit(23)))

    assert [s.usage for s in tmux.host().live_sessions()] == [usage_of(session)]


@pytest.mark.parametrize(
    "unknown",
    [
        reported(None),
        reported(8, usage=None),
        reported(0, usage=NOT_YET_USED),
        {"context_window": None},
        {},
    ],
    ids=["no-percentage", "no-usage", "all-zeros", "null-window", "no-window"],
)
def test_a_report_replaces_the_context_figure_even_with_unknown(
    session: Session, unknown: dict[str, Any]
) -> None:
    session.status_line(reported(55, five_hour=limit(23)))

    session.status_line(unknown)

    assert figures(usage_of(session)) == (None, 23, None)


def test_a_report_lacking_a_window_keeps_the_sessions_last_one(session: Session) -> None:
    session.status_line(reported(1, five_hour=limit(10), seven_day=limit(20, A_WEEK_ON)))

    session.status_line(reported(2, five_hour=limit(11)))

    assert figures(usage_of(session)) == (2, 11, 20)


def test_a_limit_repeated_unchanged_keeps_the_time_it_was_first_reported(
    session: Session,
) -> None:
    session.status_line(reported(1, five_hour=limit(10), seven_day=limit(20, A_WEEK_ON)))
    first = usage_of(session)
    assert first is not None and first.five_hour is not None

    session.status_line(reported(1, five_hour=limit(10), seven_day=limit(20, A_WEEK_ON)))
    assert usage_of(session) == first  # nothing for the watch to tell a page of

    session.status_line(reported(2, five_hour=limit(10), seven_day=limit(21, A_WEEK_ON)))
    then = usage_of(session)
    assert then is not None and then.seven_day is not None and first.seven_day is not None
    assert then.five_hour == first.five_hour
    assert then.seven_day.reported_at > first.seven_day.reported_at


@pytest.mark.parametrize(
    "bad",
    [None, "40", True, -1, float("nan"), float("inf")],
    ids=["null", "text", "bool", "negative", "nan", "infinite"],
)
def test_a_malformed_figure_hides_that_figure_only(session: Session, bad: object) -> None:
    outcome = session.status_line(
        reported(bad, five_hour=limit(bad), seven_day=limit(20, A_WEEK_ON))
    )

    assert outcome == SILENT_SUCCESS
    assert figures(usage_of(session)) == (None, None, 20)


@pytest.mark.parametrize(
    "window",
    [
        None,
        40,
        [],
        {},
        {"used_percentage": 40},
        limit(40, None),
        limit(40, "soon"),
        limit(40, 1e30),
    ],
)
def test_a_malformed_window_is_left_out(session: Session, window: object) -> None:
    session.status_line(reported(8, five_hour=window, seven_day=limit(20, A_WEEK_ON)))

    assert figures(usage_of(session)) == (8, None, 20)


@pytest.mark.parametrize(
    "data",
    ["", "not JSON", "[1]", '{"context_window": 3, "rate_limits": 4}', "[" * 100_000],
    ids=["empty", "text", "array", "wrong-types", "too-deep"],
)
def test_data_that_cannot_be_read_causes_no_error(session: Session, data: str) -> None:
    assert session.status_line(data) == SILENT_SUCCESS

    usage = usage_of(session)
    assert usage is None or figures(usage) == (None, None, None)


def test_a_report_leaves_the_session_state_and_conversation_alone(session: Session) -> None:
    session.report(session_start(), prompt_submitted())
    before = session.listed()

    session.status_line(reported(8, five_hour=limit(23)))

    after = session.listed()
    assert (after.reported, after.conversation_id) == (before.reported, before.conversation_id)


def test_a_status_line_run_outside_a_session_of_cdecks_records_nothing(session: Session) -> None:
    session.status_line(reported(8), TMUX="")

    assert usage_of(session) is None


def test_a_session_that_ends_takes_its_usage_with_it(session: Session, tmux: Tmux) -> None:
    session.status_line(reported(8, five_hour=limit(23)))
    session.host.stop(session.task_id)

    session.host.launch(session.task_id, str(session.directory), new())

    assert usage_of(session) is None


def test_a_damaged_record_of_usage_is_taken_for_none(session: Session, tmux: Tmux) -> None:
    tmux.run("set-option", "-p", "-t", "=task-1:", "@cdeck_usage", "{oops")

    assert usage_of(session) is None

    session.status_line(reported(8))
    assert figures(usage_of(session)) == (8, None, None)


def test_a_session_whose_tmux_session_the_user_renamed_is_still_listed(
    session: Session, tmux: Tmux
) -> None:
    tmux.run("rename-session", "-t", "=task-1:", "old task-1")

    assert [s.task_id for s in session.host.live_sessions()] == [1]


@pytest.mark.parametrize(
    "damaged",
    [
        {"context": "8", "five_hour": None, "seven_day": None},
        {"context": 8, "five_hour": {"used": 1, "resets_at": "x", "reported_at": 1}},
        {"context": 8, "five_hour": {"used": 1, "resets_at": 1, "reported_at": 1e30}},
        {"context": 8, "five_hour": 3},
    ],
    ids=["context", "reset-time", "report-time", "window"],
)
def test_a_damaged_figure_in_a_record_is_left_out(
    session: Session, tmux: Tmux, damaged: dict[str, Any]
) -> None:
    week = {"used": 20, "resets_at": A_WEEK_ON, "reported_at": 1}
    recorded = json.dumps({**damaged, "seven_day": week}, separators=(",", ":"))
    tmux.run("set-option", "-p", "-t", "=task-1:", "@cdeck_usage", recorded)

    context, five_hour, seven_day = figures(usage_of(session))

    assert (five_hour, seven_day) == (None, 20)
    assert context in (None, 8)


def test_a_models_name_with_spaces_is_reported_by_the_host(session: Session) -> None:
    data = {**reported(8), "model": {"id": "claude-opus-4-1", "display_name": "Opus 4.1"}}

    session.status_line(data)

    usage = usage_of(session)
    assert usage is not None and usage.model == "Opus 4.1"
    assert usage.context_percentage == 8
