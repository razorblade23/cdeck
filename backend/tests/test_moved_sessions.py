"""The real Session host following the Agent's pane after the user has moved it, or closed it from
outside, in a real tmux on a private socket.

Every Session here runs a stand-in `claude`. "Mine" is a tmux session of the user's own.
"""

import time
from dataclasses import replace
from pathlib import Path

import pytest
from helpers import live_ids
from hook_events import (
    Session,
    permission_asked,
    prompt_submitted,
    session_start,
    tool_ended,
    turn_ended,
)
from test_session_usage import figures, reported
from test_sync_timer import wait_until
from tmux_server import CONVERSATION_ID, Tmux, new, project_dir

from cdeck.session_host import SessionHostError, TmuxSessionHost


def tmux_ok(tmux: Tmux, *args: str) -> str:
    """Use tmux as the user would, which must succeed, and return what it prints."""
    result = tmux.run(*args)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def users_session(tmux: Tmux, name: str = "mine") -> None:
    """A tmux session of the user's own, which also keeps the server up."""
    kept = (";", "set-option", "-t", f"={name}:", "destroy-unattached", "off")
    tmux_ok(tmux, "new-session", "-d", "-s", name, "sleep", "60", *kept)


def agent_pane(tmux: Tmux, task_id: int = 1) -> str:
    """The id of the pane of the Task's Agent, wherever it is; empty if it is gone."""
    panes = tmux_ok(tmux, "list-panes", "-a", "-F", "#{pane_id} #{@cdeck_claude}")
    found = {line.split()[0] for line in panes.splitlines() if line.endswith(f" {task_id}")}
    return "".join(found)


def panes_of(tmux: Tmux, session: str) -> list[str]:
    """The ids of the panes of the tmux session, in all its windows."""
    return tmux_ok(tmux, "list-panes", "-s", "-t", f"={session}:", "-F", "#{pane_id}").split()


def add_pane(tmux: Tmux, session: str) -> str:
    """Split the tmux session's window, as the user might, and return the new pane's id."""
    form = ("-P", "-F", "#{pane_id}")
    return tmux_ok(tmux, "split-window", "-d", *form, "-t", f"={session}:", "sleep", "60")


def move_agent(tmux: Tmux, to: str = "mine", task_id: int = 1) -> str:
    """Move the Agent's pane into the tmux session, and return its id."""
    pane = agent_pane(tmux, task_id)
    tmux_ok(tmux, "join-pane", "-d", "-s", pane, "-t", f"={to}:")
    return pane


def staying_claude(tmp_path: Path) -> str:
    """A stand-in `claude` that stays whatever the test lets the others do."""
    claude = tmp_path / "staying-claude"
    claude.write_text("#!/bin/sh\nexec sleep 60\n")
    claude.chmod(0o755)
    return str(claude)


def launched(tmux: Tmux, tmp_path: Path, task_id: int = 1, **options) -> TmuxSessionHost:
    host = tmux.host(**options)
    directory = project_dir(tmp_path, f"project-{task_id}")
    host.launch(task_id, str(directory), new(f"Task: {task_id}"))
    return host


@pytest.mark.parametrize("others_left", [True, False], ids=["leaving-panes", "all-there-was"])
def test_a_moved_agent_is_still_the_tasks_live_session(
    tmux: Tmux, tmp_path: Path, others_left: bool
) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path)
    if others_left:
        add_pane(tmux, "task-1")
    [before] = host.live_sessions()

    pane = move_agent(tmux)

    [after] = host.live_sessions()
    assert (after.task_id, after.started_at, after.shared) == (1, before.started_at, False)
    # A move is a change of its own, for the watch to tell of.
    assert before.moved_to is None
    assert after.moved_to is not None and after.moved_to.endswith(f".{pane}")

    tmux_ok(tmux, "break-pane", "-d", "-s", pane, "-t", "=mine:")

    [again] = host.live_sessions()
    assert again.moved_to not in (None, after.moved_to)


@pytest.mark.parametrize("others_left", [True, False], ids=["leaving-panes", "all-there-was"])
def test_a_task_whose_agent_was_moved_gets_no_second_session(
    tmux: Tmux, tmp_path: Path, others_left: bool
) -> None:
    users_session(tmux, "my work")
    host = launched(tmux, tmp_path)
    if others_left:
        add_pane(tmux, "task-1")
    move_agent(tmux, "my work")
    before = tmux.session_names()
    opened: list[bool] = []

    with pytest.raises(SessionHostError, match="already has a live Session"):
        host.launch(1, str(tmp_path), new(), on_open=lambda: opened.append(True))

    assert opened == []
    assert tmux.session_names() == before
    assert live_ids(host) == [1]


def test_a_pane_listed_in_several_sessions_is_one_session(tmux: Tmux, tmp_path: Path) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path)
    tmux_ok(tmux, "link-window", "-d", "-s", "=task-1:", "-t", "=mine:")
    tmux_ok(tmux, "new-session", "-d", "-s", "grouped", "-t", "=task-1")

    [live] = host.live_sessions()

    assert (live.task_id, live.shared) == (1, False)


def test_two_tasks_agents_in_one_tmux_session_are_shared(tmux: Tmux, tmp_path: Path) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path, 1)
    launched(tmux, tmp_path, 2)

    move_agent(tmux, "task-1", task_id=2)

    assert sorted((s.task_id, s.shared) for s in host.live_sessions()) == [(1, True), (2, True)]


def assert_ends(tmux: Tmux, host: TmuxSessionHost, how: str, pane: str) -> None:
    """End Task 1's Session: by Stop, by its `claude` exiting or by the user closing its pane."""
    if how == "stopped":
        host.stop(1)
    elif how == "exits":
        tmux.let_claude_exit()
    else:
        tmux_ok(tmux, how, "-t", pane)
    wait_until(lambda: agent_pane(tmux) == "")


@pytest.mark.parametrize("how", ["stopped", "exits"])
def test_ending_a_moved_session_ends_its_pane_and_closes_the_leftover(
    tmux: Tmux, tmp_path: Path, how: str
) -> None:
    users_session(tmux)
    [users_pane] = panes_of(tmux, "mine")
    host = launched(tmux, tmp_path)
    add_pane(tmux, "task-1")
    pane = move_agent(tmux)

    assert_ends(tmux, host, how, pane)

    wait_until(lambda: tmux.session_names() == ["mine"])
    assert panes_of(tmux, "mine") == [users_pane]
    assert live_ids(host) == []


@pytest.mark.parametrize("how", ["stopped", "exits", "kill-pane", "kill-window"])
def test_ending_a_session_leaves_another_tasks_agent_moved_into_it_running(
    tmux: Tmux, tmp_path: Path, how: str
) -> None:
    host = launched(tmux, tmp_path, 1)
    launched(tmux, tmp_path, 2, claude_command=staying_claude(tmp_path))
    pane, other = agent_pane(tmux, 1), agent_pane(tmux, 2)
    if how == "kill-window":  # its own window, so that only the one goes
        tmux_ok(tmux, "break-pane", "-d", "-s", other, "-t", "=task-1:")
    else:
        move_agent(tmux, "task-1", task_id=2)

    assert_ends(tmux, host, how, pane)

    wait_until(lambda: live_ids(host) == [2])
    assert panes_of(tmux, "task-1") == [other]
    assert tmux.session_names() == ["task-1"]


@pytest.mark.parametrize("how", ["stopped", "exits"])
def test_ending_another_tasks_agent_moved_into_a_session_leaves_that_sessions_own(
    tmux: Tmux, tmp_path: Path, how: str
) -> None:
    host = launched(tmux, tmp_path, 1, claude_command=staying_claude(tmp_path))
    launched(tmux, tmp_path, 2)
    own = agent_pane(tmux, 1)
    move_agent(tmux, "task-1", task_id=2)

    if how == "stopped":
        host.stop(2)
    else:
        tmux.let_claude_exit()

    wait_until(lambda: live_ids(host) == [1])
    wait_until(lambda: tmux.session_names() == ["task-1"])
    assert panes_of(tmux, "task-1") == [own]


@pytest.mark.parametrize("how", ["stopped", "exits"])
def test_a_users_session_with_a_tasks_name_keeps_its_panes_as_the_agent_there_ends(
    tmux: Tmux, tmp_path: Path, how: str
) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path)
    pane = move_agent(tmux)  # all there was, so the Task's own tmux session is gone
    tmux_ok(tmux, "rename-session", "-t", "=mine", "task-1")
    users_panes = [p for p in panes_of(tmux, "task-1") if p != pane]

    assert_ends(tmux, host, how, pane)

    assert panes_of(tmux, "task-1") == users_panes
    host.stop(1)  # again, with no Agent anywhere
    assert panes_of(tmux, "task-1") == users_panes


def test_stopping_ends_every_pane_of_the_task(tmux: Tmux, tmp_path: Path) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path)
    extra = add_pane(tmux, "mine")
    tmux_ok(tmux, "set-option", "-p", "-t", extra, "@cdeck_claude", "1")

    host.stop(1)

    assert agent_pane(tmux) == ""
    assert tmux.session_names() == ["mine"]


def test_stopping_with_the_agent_gone_leaves_what_still_runs(tmux: Tmux, tmp_path: Path) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path)
    added = add_pane(tmux, "task-1")
    close_from_outside(tmux)

    host.stop(1)

    assert panes_of(tmux, "task-1") == [added]


def test_a_stop_of_a_session_linked_elsewhere_ends_only_the_agents_pane(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path)
    added = add_pane(tmux, "task-1")
    tmux_ok(tmux, "link-window", "-d", "-s", "=task-1:", "-t", "=mine:")

    host.stop(1)

    assert agent_pane(tmux) == ""
    assert tmux.session_names() == ["mine"]
    assert added in panes_of(tmux, "mine")  # what the user linked stays


def close_from_outside(tmux: Tmux, task_id: int = 1) -> None:
    """Close the Task's Agent's pane as typed in a pane of the user's own in "mine": tmux then
    runs no hook of the tmux session the pane was in.
    """
    [outside, *_] = panes_of(tmux, "mine")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TMUX_PANE", outside)
        tmux_ok(tmux, "kill-pane", "-t", agent_pane(tmux, task_id))


def outside_kill(tmux: Tmux, host: TmuxSessionHost) -> list[str]:
    """Close Claude's pane from outside its tmux session, where the user added panes, and return
    the ids of those.
    """
    added = [add_pane(tmux, "task-1")]
    close_from_outside(tmux)
    assert live_ids(host) == []
    return added


def test_a_leftover_is_renamed_out_of_the_way_by_the_next_launch(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path)
    first = outside_kill(tmux, host)

    host.launch(1, str(tmp_path), new())

    assert sorted(tmux.session_names()) == ["mine", "task-1", "task-1-left"]
    assert panes_of(tmux, "task-1-left") == first
    assert tmux_ok(tmux, "show-hooks", "-t", "=task-1-left:") == ""
    assert live_ids(host) == [1]

    second = outside_kill(tmux, host)
    host.launch(1, str(tmp_path), new())
    third = outside_kill(tmux, host)
    host.launch(1, str(tmp_path), new())

    assert sorted(tmux.session_names()) == [
        "mine",
        "task-1",
        "task-1-left",
        "task-1-left-2",
        "task-1-left-3",
    ]
    assert panes_of(tmux, "task-1-left-2") == second
    assert panes_of(tmux, "task-1-left-3") == third


def test_a_leftover_holding_another_tasks_agent_is_renamed_with_it_running(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    host = launched(tmux, tmp_path, 1)
    launched(tmux, tmp_path, 2, claude_command=staying_claude(tmp_path))
    move_agent(tmux, "task-1", task_id=2)
    close_from_outside(tmux)

    host.launch(1, str(tmp_path), new())

    assert sorted(live_ids(host)) == [1, 2]
    assert panes_of(tmux, "task-1-left") == [agent_pane(tmux, 2)]


@pytest.mark.parametrize("holding_the_agent", [False, True], ids=["empty", "agent-moved-there"])
def test_a_users_own_session_with_a_tasks_name_refuses_a_launch_untouched(
    tmux: Tmux, tmp_path: Path, holding_the_agent: bool
) -> None:
    users_session(tmux)
    host = tmux.host()
    if holding_the_agent:
        host = launched(tmux, tmp_path)
        move_agent(tmux)
        tmux_ok(tmux, "rename-session", "-t", "=mine", "task-1")
    else:
        users_session(tmux, "task-1")
    before = tmux_ok(tmux, "list-panes", "-a", "-F", "#{session_name} #{pane_id}")

    with pytest.raises(SessionHostError, match="duplicate session"):
        host.launch(1, str(tmp_path), new())
    host.stop(2)

    assert tmux_ok(tmux, "list-panes", "-a", "-F", "#{session_name} #{pane_id}") == before


def test_a_failed_launch_of_a_moved_agent_leaves_the_users_session_alone(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    [users_pane] = panes_of(tmux, "mine")
    claude = tmp_path / "exiting-claude"
    claude.write_text("#!/bin/sh\nsleep 0.5\nexit 1\n")
    claude.chmod(0o755)
    host = tmux.host(claude_command=str(claude), watch_seconds=10)

    def move() -> None:
        add_pane(tmux, "task-1")
        move_agent(tmux)

    with pytest.raises(SessionHostError, match="exited with status 1"):
        host.launch(1, str(tmp_path), new(), on_open=move)

    assert tmux.session_names() == ["mine"]
    assert panes_of(tmux, "mine") == [users_pane]


def moved_session(tmux: Tmux, tmp_path: Path, task_id: int = 1) -> Session:
    """A launched Session whose Agent reports what the test has it report."""
    return Session(tmux, project_dir(tmp_path, f"project-{task_id}"), task_id)


def test_a_moved_agent_goes_on_reporting_and_keeps_what_it_reported_before(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    session = moved_session(tmux, tmp_path)
    session.report(session_start(), prompt_submitted())
    session.status_line(reported(8))
    before = session.listed()
    options = tmux_ok(tmux, "show-options", "-t", "=mine:")

    move_agent(tmux)

    assert replace(session.listed(), moved_to=None) == before
    assert (before.conversation_id, figures(before.usage)[0]) == (CONVERSATION_ID, 8)
    assert before.main_turn_over is False

    session.report(turn_ended(last_assistant_message="moved and done"))
    session.status_line(reported(41))

    assert session.state() == "ready"
    assert session.listed().main_turn_over is True
    assert figures(session.listed().usage)[0] == 41
    assert tmux_ok(tmux, "show-options", "-t", "=mine:") == options

    session.report(session_start("clear"))
    assert session.listed().conversation_id is None
    session.report(prompt_submitted())
    assert session.listed().conversation_id == CONVERSATION_ID

    session.host.stop(1)
    [exchange] = session.host.ended_exchanges()
    assert exchange.reply == "moved and done"


def test_two_moved_agents_in_one_tmux_session_keep_records_of_their_own(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    one, two = moved_session(tmux, tmp_path, 1), moved_session(tmux, tmp_path, 2)
    move_agent(tmux, task_id=1)
    move_agent(tmux, task_id=2)

    one.report(prompt_submitted(), permission_asked())
    one.status_line(reported(11))
    two.report(session_start())
    two.status_line(reported(22))

    assert (one.state(), two.state()) == ("needs_input", "ready")
    assert [figures(s.listed().usage)[0] for s in (one, two)] == [11, 22]
    assert (one.listed().conversation_id, two.listed().conversation_id) == (CONVERSATION_ID, None)

    one.report(tool_ended("Bash"))

    assert (one.state(), two.state()) == ("working", "ready")


def test_an_agent_moved_into_another_tasks_session_takes_none_of_its_records(
    tmux: Tmux, tmp_path: Path
) -> None:
    one, two = moved_session(tmux, tmp_path, 1), moved_session(tmux, tmp_path, 2)
    one.report(prompt_submitted())
    one.status_line(reported(11))

    move_agent(tmux, "task-1", task_id=2)

    listed = two.listed()
    assert (listed.reported, listed.conversation_id, listed.usage) == (None, None, None)


def test_a_session_started_when_it_was_launched_wherever_it_is(tmux: Tmux, tmp_path: Path) -> None:
    users_session(tmux)
    # Long enough that the user's tmux session is of another second than the launch.
    wait_until(lambda: int(time.time()) > created(tmux, "mine"), seconds=3)
    host = launched(tmux, tmp_path)
    [before] = host.live_sessions()
    assert before.started_at.timestamp() > created(tmux, "mine")

    move_agent(tmux)

    [after] = host.live_sessions()
    assert after.started_at == before.started_at


def created(tmux: Tmux, session: str) -> int:
    """When the tmux session was created, in Unix time."""
    form = "#{session_created}"
    return int(tmux_ok(tmux, "display-message", "-p", "-t", f"={session}:", form))


def test_nothing_of_a_moved_session_is_taken_for_ended(tmux: Tmux, tmp_path: Path) -> None:
    users_session(tmux)
    session = moved_session(tmux, tmp_path)
    session.report(prompt_submitted(), turn_ended(last_assistant_message="done"))
    move_agent(tmux)

    session.host.paste_image(1, "shot.png", b"an image")
    session.host.remove_ended_images()

    assert list(session.host.ended_exchanges()) == []
    [image] = (tmux.exchange_dir.parent / "images").rglob("shot.png")
    assert image.read_bytes() == b"an image"
