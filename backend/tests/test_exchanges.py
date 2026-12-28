"""The exchanges Sessions save, from the hooks a Session is launched with to what the Session host
hands over once the Session has ended.

The stand-in `claude` runs the hook commands it was given through `--settings`, fed with events
like those recorded from Claude Code, in a real tmux on a private socket.
"""

import json
import os
import shlex
import shutil
import stat
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hook_events import (
    SUBAGENT,
    Session,
    StandIn,
    event,
    permission_asked,
    prompt_submitted,
    session_start,
    subagent_ended,
    subagent_task,
    tool_ended,
    turn_ended,
    turn_failed,
)
from test_sync_timer import wait_until
from tmux_server import CONVERSATION_ID, Tmux, new, project_dir

from cdeck import session_hook
from cdeck.agents import reporting
from cdeck.agents.claude_code.session_hook import EVENTS
from cdeck.session_host import SessionHostError


def replied(reply: str, *background: dict[str, str], **fields: Any) -> dict[str, Any]:
    """The end of a turn in which Claude's last message was `reply`."""
    return turn_ended(*background, last_assistant_message=reply, **fields)


def finished_turn(prompt: str, reply: str) -> list[dict[str, Any]]:
    return [prompt_submitted(prompt), replied(reply)]


def end(tmux: Tmux, session: Session) -> None:
    session.host.stop(session.task_id)


def handed_over(tmux: Tmux) -> list[tuple[int, str, str]]:
    """The Task, prompt and reply of each exchange handed over by a host made just now, as after
    a restart of cdeck.
    """
    found = tmux.host().ended_exchanges()
    return sorted((e.task_id, e.prompt, e.reply) for e in found)


def saved_files(tmux: Tmux) -> list[Path]:
    return [path for path in tmux.exchange_dir.rglob("*") if path.is_file()]


def test_no_exchanges_are_handed_over_before_any_session_has_run(tmux: Tmux) -> None:
    assert list(tmux.host().ended_exchanges()) == []


def exit_claude(tmux: Tmux, session: Session) -> None:
    tmux.let_claude_exit()
    wait_until(lambda: not session.host.live_sessions())


def kill_its_tmux_session(tmux: Tmux, session: Session) -> None:
    assert tmux.run("kill-session", "-t", "=task-1").returncode == 0


def kill_the_tmux_server(tmux: Tmux, session: Session) -> None:
    """As a reboot would."""
    assert tmux.run("kill-server").returncode == 0


@pytest.mark.parametrize("ending", [end, exit_claude, kill_its_tmux_session, kill_the_tmux_server])
def test_however_a_session_ends_its_last_exchange_is_handed_over(
    tmux: Tmux, session: Session, ending: Any
) -> None:
    before = datetime.now(UTC)
    session.report(session_start(), *finished_turn("fix the parser", "Fixed.\nNext: tests."))
    after = datetime.now(UTC)

    ending(tmux, session)

    [exchange] = tmux.host().ended_exchanges()
    assert (exchange.task_id, exchange.prompt, exchange.reply) == (
        1,
        "fix the parser",
        "Fixed.\nNext: tests.",
    )
    slack = timedelta(seconds=0.001)  # the times pass through a float
    assert before - slack <= exchange.finished_at <= after + slack
    assert before - timedelta(seconds=30) <= exchange.session_launched_at <= before + slack


def logged(session: Session) -> list[tuple[str, str | None]]:
    """The prompt and reply of each turn in the log of the live Session."""
    key = session.listed().key
    assert key is not None
    return [(turn.prompt, turn.reply) for turn in session.host.turns(key)]


def test_the_last_turns_of_a_live_session_can_be_read_with_their_times(
    tmux: Tmux, session: Session
) -> None:
    key = session.listed().key
    assert key is not None
    assert session.host.turns(key) == []

    session.report(prompt_submitted("one"))
    [begun] = session.host.turns(key)
    assert (begun.prompt, begun.reply, begun.finished_at) == ("one", None, None)
    assert begun.conversation_id == CONVERSATION_ID
    assert session.listed().main_turn_over is False

    session.report(replied("first"))
    [ended], since = session.host.turns(key), session.listed().main_turn_since
    assert (ended.prompt, ended.reply, ended.sent_at) == ("one", "first", begun.sent_at)
    # In this order, by which a turn that has ended is told from one of before the prompt.
    assert ended.finished_at is not None and since is not None
    assert begun.sent_at < ended.finished_at < since

    session.report(prompt_submitted("two"), turn_failed())
    [first, failed], since = session.host.turns(key), session.listed().main_turn_since
    assert first == ended
    assert (failed.prompt, failed.reply) == ("two", None)
    assert since is not None and ended.finished_at < failed.sent_at < since

    session.report({**prompt_submitted("three"), "session_id": "another"})  # as after `/clear`
    assert [turn.conversation_id for turn in session.host.turns(key)][1:] == [
        CONVERSATION_ID,
        "another",
    ]

    end(tmux, session)
    assert handed_over(tmux) == [(1, "one", "first")]


def test_a_prompt_that_a_turn_takes_in_is_logged_and_the_reply_is_with_it(
    session: Session,
) -> None:
    session.report(prompt_submitted("one"), tool_ended(), prompt_submitted("two"), replied("both"))

    assert logged(session) == [("one", None), ("two", "both")]


def test_each_reply_goes_to_its_own_turn_though_the_prompts_were_sent_during_the_first(
    session: Session,
) -> None:
    # As Claude Code reports prompts typed during a turn that takes none of them in.
    session.report(prompt_submitted("one"), prompt_submitted("two"), prompt_submitted("three"))

    session.report(replied("first"))
    session.report(replied("second"))
    assert logged(session) == [("one", "first"), ("two", None), ("three", "second")]
    session.report(replied("third"))
    assert logged(session) == [("one", "first"), ("two", "second"), ("three", "third")]
    session.report(replied("and more"))  # as when a Stop hook of yours has Claude carry on
    assert logged(session)[-1] == ("three", "and more")


def test_subagents_and_turns_without_a_reply_leave_the_log_as_it_is(session: Session) -> None:
    session.report(
        prompt_submitted("one"),
        {**prompt_submitted("the subagent's"), **SUBAGENT},
        replied("a subagent's own", **SUBAGENT),
        replied(" \n"),
    )

    assert logged(session) == [("one", None)]


def test_only_so_many_turns_are_logged(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    key = session.listed().key
    assert key is not None
    # Logged as the hooks do, but without starting a program for each.
    destination = reporting.ExchangeDestination(session.host._exchanges.directory, key, 1, 0)
    for number in range(reporting.MAX_TURNS + 3):
        reporting.log_prompt(destination, f"prompt {number}", "a")
    found = logged(session)
    assert len(found) == reporting.MAX_TURNS
    assert found[0] == ("prompt 3", None)

    monkeypatch.setattr(reporting, "MAX_TURNS_LENGTH", 100)
    reporting.log_prompt(destination, "x" * 60, "a")
    reporting.log_reply(destination, "y" * 60)
    assert logged(session) == [("x" * 60, "y" * 60)]  # the newest stays whole
    reporting.log_prompt(destination, "z", "a")
    assert logged(session) == [("z", None)]


def test_prompts_reported_at_once_are_all_logged(session: Session) -> None:
    session.report(*[prompt_submitted(f"report {n}") for n in range(20)], at_once=True)

    assert sorted(prompt for prompt, _ in logged(session)) == sorted(
        f"report {n}" for n in range(20)
    )


def test_a_log_that_starts_in_the_middle_of_a_turn_holds_what_follows(
    tmux: Tmux, session: Session
) -> None:
    # As in a Session whose hooks were an earlier version's until just now.
    session.report(prompt_submitted("one"))
    [log] = [path for path in saved_files(tmux) if path.suffix == ".turns"]
    log.unlink()

    session.report(replied("first"), *finished_turn("two", "second"))

    assert logged(session) == [("two", "second")]
    end(tmux, session)
    assert handed_over(tmux) == [(1, "two", "second")]
    assert [path.suffix for path in saved_files(tmux)] == [".json"]


@pytest.mark.parametrize("damage", ["{", "[1]", '[{"prompt": "one"}]', '{"a": 1}'])
def test_a_damaged_log_is_reported_and_begun_anew(
    tmux: Tmux, session: Session, damage: str
) -> None:
    session.report(*finished_turn("one", "first"))
    [log] = [path for path in saved_files(tmux) if path.suffix == ".turns"]
    log.write_text(damage)

    with pytest.raises(SessionHostError, match="damaged"):
        session.host.turns(log.stem)

    session.report(prompt_submitted("two"))
    assert logged(session) == [("two", None)]


def test_the_main_turns_time_stays_while_it_is_over(session: Session) -> None:
    session.report(prompt_submitted(), replied("done"))
    since = session.listed().main_turn_since

    session.report(session_start("clear"), subagent_ended(SUBAGENT))

    assert since is not None
    assert session.listed().main_turn_since == since


def test_nothing_is_handed_over_of_a_live_session(tmux: Tmux, session: Session) -> None:
    session.report(*finished_turn("one", "first"))

    assert list(session.host.ended_exchanges()) == []

    end(tmux, session)
    assert handed_over(tmux) == [(1, "one", "first")]


def test_only_the_last_finished_turn_is_handed_over(tmux: Tmux, session: Session) -> None:
    session.report(*finished_turn("one", "first"), *finished_turn("two", "second"))

    end(tmux, session)

    assert handed_over(tmux) == [(1, "two", "second")]


@pytest.mark.parametrize(
    "later",
    [
        [prompt_submitted("two")],
        [prompt_submitted("two"), permission_asked(), tool_ended()],
        [prompt_submitted("two"), turn_failed()],
        [session_start("clear")],
        [prompt_submitted("two"), replied("  \n ")],
        [prompt_submitted("two"), turn_ended()],
    ],
    ids=["unfinished", "interrupted", "failed", "cleared", "blank-reply", "no-reply"],
)
def test_a_turn_that_does_not_finish_with_a_reply_leaves_the_exchange_before(
    tmux: Tmux, session: Session, later: list[dict[str, Any]]
) -> None:
    session.report(*finished_turn("one", "first"), *later)

    end(tmux, session)

    assert handed_over(tmux) == [(1, "one", "first")]


def test_the_prompt_of_an_exchange_is_the_one_sent_before_its_turn_ended(
    tmux: Tmux, session: Session
) -> None:
    session.report(prompt_submitted("one"), turn_failed(), *finished_turn("two", "second"))

    end(tmux, session)

    assert handed_over(tmux) == [(1, "two", "second")]


def test_a_turn_taken_on_without_a_new_prompt_keeps_the_prompt(
    tmux: Tmux, session: Session
) -> None:
    # As when a Stop hook of the user's has Claude carry on.
    session.report(*finished_turn("one", "first"), replied("and more"))

    end(tmux, session)

    assert handed_over(tmux) == [(1, "one", "and more")]


def test_a_turn_without_any_prompt_reported_is_handed_over_all_the_same(
    tmux: Tmux, session: Session
) -> None:
    session.report(replied("hello"))

    end(tmux, session)

    assert handed_over(tmux) == [(1, "", "hello")]


def test_subagent_turns_do_not_count(tmux: Tmux, session: Session) -> None:
    session.report(
        prompt_submitted("one"),
        replied("a subagent's own", **SUBAGENT),
        {**subagent_ended(SUBAGENT), "last_assistant_message": "the subagent's last"},
        {**prompt_submitted("the subagent's"), **SUBAGENT},
        replied("started a subagent", subagent_task(SUBAGENT)),
        replied("a subagent's again", **SUBAGENT),
    )

    end(tmux, session)

    assert handed_over(tmux) == [(1, "one", "started a subagent")]


@pytest.mark.parametrize(
    "events",
    [
        [],
        [session_start(), session_start("clear")],
        [prompt_submitted()],
        [prompt_submitted(), turn_failed()],
        [event("SubagentStop", last_assistant_message="its own", **SUBAGENT)],
    ],
    ids=["nothing", "no-prompt", "unfinished", "failed", "subagent-only"],
)
def test_a_session_with_no_finished_turn_hands_over_nothing_and_leaves_no_file(
    tmux: Tmux, session: Session, events: list[dict[str, Any]]
) -> None:
    session.report(*events)
    end(tmux, session)

    assert handed_over(tmux) == []
    assert saved_files(tmux) == []


def test_text_is_handed_over_as_it_was_given(tmux: Tmux, session: Session) -> None:
    prompt = 'a "b" \\ c;\n\t#{pid} $(touch pwned) é ✓ ' + "x" * 200_000
    reply = "done\r\n\x1b[31m 😀\n" + "y" * 200_000
    session.report(*finished_turn(prompt, reply))

    end(tmux, session)

    assert handed_over(tmux) == [(1, prompt, reply)]


def test_a_lone_surrogate_is_replaced(tmux: Tmux, session: Session) -> None:
    session.report(*finished_turn("odd \ud800 prompt", "odd \udfff reply"))

    end(tmux, session)

    assert handed_over(tmux) == [(1, "odd ? prompt", "odd ? reply")]


def test_each_session_of_one_task_keeps_its_own_exchange(tmux: Tmux, tmp_path: Path) -> None:
    directory = project_dir(tmp_path)
    first = Session(tmux, directory)
    first.report(*finished_turn("one", "first"))
    end(tmux, first)

    # A Resume straight away, before anything has asked for the first one's exchange.
    second = Session(tmux, directory)
    assert handed_over(tmux) == [(1, "one", "first")]
    second.report(prompt_submitted("two"))
    assert handed_over(tmux) == [(1, "one", "first")]
    second.report(replied("second"))
    assert handed_over(tmux) == [(1, "one", "first")]
    end(tmux, second)

    assert handed_over(tmux) == [(1, "one", "first"), (1, "two", "second")]
    earlier, later = sorted(tmux.host().ended_exchanges(), key=lambda e: e.finished_at)
    assert (earlier.reply, later.reply) == ("first", "second")
    assert earlier.session_launched_at < later.session_launched_at


def test_the_exchanges_of_several_tasks_are_told_apart(tmux: Tmux, tmp_path: Path) -> None:
    one = Session(tmux, project_dir(tmp_path, "one"), 1)
    twelve = Session(tmux, project_dir(tmp_path, "twelve"), 12)
    one.report(*finished_turn("one", "first"))
    twelve.report(*finished_turn("twelve", "twelfth"))

    end(tmux, one)
    assert handed_over(tmux) == [(1, "one", "first")]

    end(tmux, twelve)
    assert handed_over(tmux) == [(1, "one", "first"), (12, "twelve", "twelfth")]


def test_a_discarded_exchange_is_gone_and_leaves_no_file(tmux: Tmux, tmp_path: Path) -> None:
    one = Session(tmux, project_dir(tmp_path, "one"), 1)
    two = Session(tmux, project_dir(tmp_path, "two"), 2)
    for session in (one, two):
        # The prompt of an unfinished turn is saved too, and is to go with the rest.
        session.report(*finished_turn("done", f"of {session.task_id}"), prompt_submitted("more"))
        end(tmux, session)
    host = tmux.host()
    first, second = sorted(host.ended_exchanges(), key=lambda e: e.task_id)

    host.discard_exchange(first)

    assert list(tmux.host().ended_exchanges()) == [second]
    host.discard_exchange(first)  # one already gone
    host.discard_exchange(second)
    assert handed_over(tmux) == []
    assert saved_files(tmux) == []


def test_a_damaged_file_does_not_keep_other_exchanges_back(tmux: Tmux, tmp_path: Path) -> None:
    damaged = Session(tmux, project_dir(tmp_path, "one"), 1)
    damaged.report(*finished_turn("one", "first"))
    end(tmux, damaged)
    for path in saved_files(tmux):
        path.write_text('{"task_id": ')
    whole = Session(tmux, project_dir(tmp_path, "two"), 2)
    whole.report(*finished_turn("two", "second"))
    end(tmux, whole)

    assert handed_over(tmux) == [(2, "two", "second")]


def test_nothing_is_handed_over_while_tmux_cannot_be_queried(
    tmux: Tmux, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.report(*finished_turn("one", "first"))
    end(tmux, session)

    with monkeypatch.context() as patched:
        patched.setenv("PATH", "")
        with pytest.raises(SessionHostError):
            tmux.host().ended_exchanges()

    assert handed_over(tmux) == [(1, "one", "first")]


@pytest.fixture
def open_umask() -> Iterator[None]:
    """Have new files readable by all unless whoever makes them says otherwise."""
    before = os.umask(0)
    try:
        yield
    finally:
        os.umask(before)


def test_what_is_saved_is_readable_only_by_the_user(
    open_umask: None, tmux: Tmux, session: Session
) -> None:
    session.report(*finished_turn("one", "first"), prompt_submitted("two"))

    found = [tmux.exchange_dir, *tmux.exchange_dir.rglob("*")]
    assert saved_files(tmux)
    for path in found:
        expected = 0o700 if path.is_dir() else 0o600
        assert stat.S_IMODE(path.stat().st_mode) == expected, path


def test_hooks_succeed_and_record_the_state_where_nothing_can_be_saved(
    tmux: Tmux, session: Session
) -> None:
    shutil.rmtree(tmux.exchange_dir, ignore_errors=True)
    tmux.exchange_dir.write_text("in the way")

    session.report(*finished_turn("one", "first"))  # which checks that every hook is silent

    assert session.state() == "ready"


def test_many_hooks_ending_turns_at_once_leave_one_whole_exchange(
    tmux: Tmux, session: Session
) -> None:
    session.report(prompt_submitted("one"))

    session.report(*[replied(f"reply {n}") for n in range(20)], at_once=True)
    end(tmux, session)

    [(task_id, prompt, reply)] = handed_over(tmux)
    assert (task_id, prompt) == (1, "one")
    assert reply.startswith("reply ")


def test_the_exchanges_are_kept_in_the_users_data_directory(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data home"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    host = tmux.host(exchange_dir=None)
    directory = project_dir(tmp_path)
    host.launch(1, str(directory), new())
    StandIn(directory).report(*finished_turn("one", "first"))

    assert [path for path in (data / "cdeck").rglob("*") if path.is_file()]
    host.stop(1)
    assert [e.reply for e in host.ended_exchanges()] == ["first"]


@pytest.mark.parametrize("set_to", [None, "", "relative/path"])
def test_without_a_data_directory_set_the_one_in_the_home_directory_is_used(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, set_to: str | None
) -> None:
    home = project_dir(tmp_path, "home")
    monkeypatch.setenv("HOME", str(home))
    if set_to is None:
        monkeypatch.delenv("XDG_DATA_HOME")
    else:
        monkeypatch.setenv("XDG_DATA_HOME", set_to)
    host = tmux.host(exchange_dir=None)
    directory = project_dir(tmp_path)
    host.launch(1, str(directory), new())

    StandIn(directory).report(*finished_turn("one", "first"))

    assert [path for path in (home / ".local/share/cdeck").rglob("*") if path.is_file()]


def test_a_session_launched_by_an_earlier_version_records_its_state_and_saves_nothing(
    tmux: Tmux, tmp_path: Path
) -> None:
    # The hook command as it was given to Sessions before exchanges were saved.
    run = [sys.executable, "-I", "-S", session_hook.__file__, shutil.which("tmux")]
    command = f"{shlex.join(run)} >/dev/null 2>&1 || :"
    hook = {"type": "command", "command": command, "timeout": 5}
    settings = {"hooks": {name: [{"hooks": [hook]}] for name in EVENTS}}
    directory = project_dir(tmp_path)
    opened = tmux.run(
        *("new-session", "-d", "-s", "task-1", "-c", str(directory), "--"),
        *(str(tmux.claude), "--settings", json.dumps(settings)),
        *(";", "set-option", "-p", "-t", "=task-1:", "@cdeck_claude", "1"),
    )
    assert opened.returncode == 0, opened.stderr
    host = tmux.host()

    StandIn(directory).report(*finished_turn("one", "first"))

    [live] = host.live_sessions()
    assert live.reported is not None and live.reported.state == "ready"
    host.stop(1)
    assert list(host.ended_exchanges()) == []
    assert saved_files(tmux) == []
