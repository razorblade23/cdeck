"""The Terminal and the attach command of Sessions whose Agent's pane the user has moved, and of
Sessions launched by an earlier version of cdeck, in a real tmux on a private socket.
"""

import asyncio
import base64
import contextlib
import json
import shlex
import shutil
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import live_ids
from hook_events import SUBAGENT, StandIn, shell_started, turn_ended
from starlette.testclient import WebSocketTestSession
from test_moved_sessions import (
    add_pane,
    agent_pane,
    assert_ends,
    created,
    move_agent,
    panes_of,
    staying_claude,
    tmux_ok,
    users_session,
)
from test_projects import make_project
from test_session_host import (
    eventually,
    interactive_session,
    mouse,
    native_attach,
    own_option,
    read_to_the_end,
    read_until,
    viewers,
)
from test_session_usage import figures
from test_sync_timer import wait_until
from test_tasks import make_task
from tmux_server import CONVERSATION_ID, Tmux, new, project_dir

from cdeck.agents.claude_code import session_hook
from cdeck.agents.claude_code.session_hook import EVENTS
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import SHARED_SESSION_MESSAGE, SessionHostError, TmuxSessionHost


def moved_behind_a_window(tmux: Tmux, tmp_path: Path) -> tuple[TmuxSessionHost, str]:
    """A Session for Task 1 whose Agent was moved into "mine", which is showing another window,
    and the id of its pane.
    """
    users_session(tmux)
    host = interactive_session(tmux, tmp_path)
    pane = move_agent(tmux)
    tmux_ok(tmux, "new-window", "-t", "=mine:", "sleep", "60")
    return host, pane


def current_pane(tmux: Tmux, session: str) -> str:
    return tmux_ok(tmux, "display-message", "-p", "-t", f"={session}:", "#{pane_id}")


def clients_sessions(tmux: Tmux) -> list[str]:
    return tmux_ok(tmux, "list-clients", "-F", "#{session_name}").split()


def test_a_viewer_of_a_moved_session_sees_the_agents_pane_and_types_into_it(
    tmux: Tmux, tmp_path: Path
) -> None:
    host, pane = moved_behind_a_window(tmux, tmp_path)
    options = tmux_ok(tmux, "show-options", "-t", "=mine:")
    typed = tmux.claude.parent / "typed"

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"colour")
        assert clients_sessions(tmux) == ["mine"]
        assert current_pane(tmux, "mine") == pane
        await viewer.write(b"hello")
        await eventually(lambda: typed.read_bytes() == b"hello")
        await viewer.close()

    asyncio.run(view())

    assert tmux_ok(tmux, "show-options", "-t", "=mine:") == options
    assert (mouse(tmux, "mine"), own_option(tmux, "mine")) == ("off", "")


def test_the_attach_command_of_a_moved_session_shows_the_agents_pane(
    tmux: Tmux, tmp_path: Path
) -> None:
    host, pane = moved_behind_a_window(tmux, tmp_path)

    command = host.attach_command(1)

    assert command is not None
    words = shlex.split(command)
    assert words[:5] == ["tmux", "-L", tmux.socket, "attach", "-t"]
    with native_attach(command, 80, 24) as (_, shown):
        wait_until(lambda: b"colour" in b"".join(shown))
        assert current_pane(tmux, "mine") == pane


@pytest.mark.parametrize("to", ["mine", "elsewhere"])
def test_an_open_viewer_ends_when_the_agents_pane_moves(
    tmux: Tmux, tmp_path: Path, to: str, child_processes: Callable[[], list[str]]
) -> None:
    users_session(tmux)
    users_session(tmux, "elsewhere")
    host = interactive_session(tmux, tmp_path)
    add_pane(tmux, "task-1")  # so that what the viewer shows lives on

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")

        move_agent(tmux, to)

        await read_to_the_end(viewer)
        await viewer.close()
        again = host.attach(1, 80, 24)
        await read_until(again, b"colour")
        assert clients_sessions(tmux) == [to]
        await again.close()

    asyncio.run(view())

    assert child_processes() == []
    assert live_ids(host) == [1]


@contextlib.contextmanager
def terminal(host: TmuxSessionHost, tmp_path: Path) -> Iterator[WebSocketTestSession]:
    """The app's Terminal on the host's Session for Task 1, over its WebSocket."""
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    with TestClient(create_app(settings, session_host=host)) as client:
        assert make_task(client, make_project(client, tmp_path)["id"])["id"] == 1
        path = "/ws/tasks/1/terminal?columns=80&rows=24"
        with client.websocket_connect(path, headers={"origin": "http://testserver"}) as socket:
            yield socket


def received_to_the_close(socket: WebSocketTestSession) -> tuple[list[str], int]:
    """Take what the Terminal is sent until it is closed, and return the control messages and
    the code it was closed with.
    """
    texts = []
    while (message := socket.receive())["type"] != "websocket.close":
        if message.get("text") is not None:
            texts.append(json.loads(message["text"])["type"])
    return texts, message["code"]


@pytest.mark.parametrize("looked", ["polling", "on-input"])
def test_a_viewer_of_a_moved_session_never_types_where_the_agent_was(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, looked: str
) -> None:
    if looked == "on-input":  # no polling, so that only the look taken before input holds it back
        monkeypatch.setattr("cdeck.session_host.STALE_INTERVAL_SECONDS", 60)
    received = tmp_path / "received"
    users_program = f"stty raw -echo; exec cat > {shlex.quote(str(received))}"
    tmux_ok(tmux, "new-session", "-d", "-s", "mine", users_program)
    wait_until(received.exists)
    host = interactive_session(tmux, tmp_path)
    typed = tmux.claude.parent / "typed"
    pane = move_agent(tmux)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"colour")
        # To another window of the same tmux session, which leaves the viewer on the user's pane.
        tmux_ok(tmux, "break-pane", "-d", "-s", pane, "-t", "=mine:")
        assert current_pane(tmux, "mine") != pane

        if looked == "on-input":
            async with asyncio.timeout(10):
                await viewer.write(b"secret")

        await read_to_the_end(viewer)
        await viewer.close()
        again = host.attach(1, 80, 24)
        await read_until(again, b"colour")
        assert current_pane(tmux, "mine") == pane
        await again.close()

    asyncio.run(view())

    assert (typed.read_bytes(), received.read_bytes()) == (b"", b"")


def test_a_viewer_of_a_moved_session_stays_while_the_user_looks_at_another_window(
    tmux: Tmux, tmp_path: Path
) -> None:
    host, pane = moved_behind_a_window(tmux, tmp_path)
    typed = tmux.claude.parent / "typed"

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"colour")
        tmux_ok(tmux, "select-window", "-t", "=mine:1")
        assert current_pane(tmux, "mine") != pane

        await viewer.write(b"x")
        tmux_ok(tmux, "select-window", "-t", pane)

        await viewer.write(b"y")
        await eventually(lambda: typed.read_bytes().endswith(b"y"))
        await viewer.close()

    asyncio.run(view())


@pytest.mark.parametrize(
    ("happens", "told"),
    [("moves", ([], 1011)), ("exits", (["ended"], 1000))],
)
def test_a_terminal_reconnects_after_a_move_and_ends_with_the_agent(
    tmux: Tmux, tmp_path: Path, happens: str, told: tuple[list[str], int]
) -> None:
    users_session(tmux)
    host = interactive_session(tmux, tmp_path)
    if happens == "exits":
        move_agent(tmux)

    with terminal(host, tmp_path) as socket:
        socket.receive_bytes()
        if happens == "moves":
            move_agent(tmux)
        else:
            tmux.let_claude_exit()

        assert received_to_the_close(socket) == told


@pytest.mark.parametrize("how", ["claude-exits", "stopped"])
def test_a_viewer_of_a_users_session_ends_with_the_agent_there(
    tmux: Tmux, tmp_path: Path, how: str
) -> None:
    host, _ = moved_behind_a_window(tmux, tmp_path)
    tmux_ok(tmux, "set-option", "-g", "detach-on-destroy", "off")

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")

        if how == "stopped":
            host.stop(1)
        else:
            tmux.let_claude_exit()

        await read_to_the_end(viewer)
        await viewer.close()

    asyncio.run(view())

    assert tmux.session_names() == ["mine"]
    wait_until(lambda: viewers(tmux) == [])


def test_a_viewer_of_no_session_ends_at_once_whatever_has_its_name(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux, "task-1")
    host = tmux.host()

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_to_the_end(viewer)
        await viewer.write(b"nothing")
        viewer.resize(90, 20)
        await viewer.close()

    asyncio.run(view())

    assert viewers(tmux) == []


def test_two_agents_in_one_tmux_session_have_no_terminal_nor_command(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    host = interactive_session(tmux, tmp_path)
    tmux.host(claude_command=staying_claude(tmp_path)).launch(2, str(tmp_path), new("Task: u"))
    move_agent(tmux, "task-1", task_id=2)

    for task_id in (1, 2):
        assert host.attach_command(task_id) is None
        with pytest.raises(SessionHostError) as raised:
            host.attach(task_id, 80, 24)
        assert str(raised.value) == SHARED_SESSION_MESSAGE

    host.stop(1)

    assert live_ids(host) == [2]
    assert host.attach_command(2) is not None


def test_nothing_typed_into_an_open_viewer_reaches_another_tasks_agent(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No polling, so that only the look taken before input is passed on can hold it back.
    monkeypatch.setattr("cdeck.session_host.STALE_INTERVAL_SECONDS", 60)
    users_session(tmux)
    host = interactive_session(tmux, tmp_path)
    typed = tmux.claude.parent / "typed"
    received = tmp_path / "received"
    other = tmp_path / "other-claude"
    other.write_text(f"#!/bin/sh\nstty raw -echo\nexec cat > {shlex.quote(str(received))}\n")
    other.chmod(0o755)
    tmux.host(claude_command=str(other)).launch(2, str(tmp_path), new("Task: u"))
    wait_until(received.exists)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"colour")
        moved = move_agent(tmux, "task-1", task_id=2)
        tmux_ok(tmux, "select-pane", "-t", moved)
        assert current_pane(tmux, "task-1") == moved

        async with asyncio.timeout(10):
            await viewer.write(b"secret")

        await read_to_the_end(viewer)
        await viewer.close()

    asyncio.run(view())

    assert (typed.read_bytes(), received.read_bytes()) == (b"", b"")


def test_nothing_is_typed_while_tmux_cannot_say_what_a_viewer_shows(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = interactive_session(tmux, tmp_path)
    typed = tmux.claude.parent / "typed"
    broken = tmp_path / "broken" / "tmux"
    broken.parent.mkdir()
    broken.write_text("#!/bin/sh\necho 'lost server' >&2\nexit 1\n")
    broken.chmod(0o755)

    async def view() -> None:
        viewer = host.attach(1, 80, 24)
        await read_until(viewer, b"size ")
        with monkeypatch.context() as patch:
            patch.setenv("PATH", str(broken.parent))
            await viewer.write(b"lost")
        await viewer.write(b"kept")
        await eventually(lambda: typed.read_bytes() == b"kept")
        await viewer.close()

    asyncio.run(view())


@pytest.mark.parametrize("how", ["claude-exits", "stopped", "kill-pane", "kill-window"])
@pytest.mark.parametrize("where", ["into-the-ending-one", "ending-one-into-it"])
def test_a_shared_session_closing_leaves_no_error_for_the_next_viewer(
    tmux: Tmux, tmp_path: Path, where: str, how: str
) -> None:
    users_session(tmux)
    tmux.host(claude_command=staying_claude(tmp_path)).launch(2, str(tmp_path), new("Task: u"))
    host = interactive_session(tmux, tmp_path)
    if where == "into-the-ending-one":
        move_agent(tmux, "task-1", task_id=2)
    else:
        move_agent(tmux, "task-2", task_id=1)
    if how == "kill-window":  # each in a window of its own, so that only the one goes
        session = "task-1" if where == "into-the-ending-one" else "task-2"
        tmux_ok(tmux, "break-pane", "-d", "-s", agent_pane(tmux), "-t", f"={session}:")

    assert_ends(tmux, host, {"claude-exits": "exits"}.get(how, how), agent_pane(tmux))

    wait_until(lambda: live_ids(host) == [2])
    other = agent_pane(tmux, 2)

    async def view() -> None:
        # tmux shows an error it kept from a command that no client ran to the next client to
        # join, putting the pane into a mode that takes what is typed.
        viewer = tmux.host().attach(2, 80, 24)
        await eventually(lambda: viewers(tmux))
        mode = tmux_ok(tmux, "display-message", "-p", "-t", other, "#{pane_in_mode}")
        assert mode == "0", tmux_ok(tmux, "capture-pane", "-p", "-M", "-t", other)
        await viewer.close()

    asyncio.run(view())


def launched_by_an_earlier_version(tmux: Tmux, tmp_path: Path, task_id: int = 1) -> StandIn:
    """A Session as cdeck launched it before its records were on the Agent's pane: they are on
    the tmux session, which is marked only by its hooks. The stand-in's reports go through the
    hook cdeck has now, which a running Session runs by its path.
    """
    run = [sys.executable, "-I", "-S", session_hook.__file__, shutil.which("tmux")]
    command = f"{shlex.join(run)} >/dev/null 2>&1 || :"
    hook = {"type": "command", "command": command, "timeout": 5}
    settings = {"hooks": {name: [{"hooks": [hook]}] for name in EVENTS}}
    directory = project_dir(tmp_path, f"old-{task_id}")
    name = f"task-{task_id}"
    target = ("-t", f"={name}:")
    marked = f"#{{?#{{==:#{{@cdeck_claude}},{task_id}}},yes,}}"
    close = f"if-shell -F -t ={name}: '#{{S:#{{W:#{{P:{marked}}}}}}}' '' 'kill-session -t ={name}'"
    record = {
        "activity": "working",
        "prompts": [],
        "failed": False,
        "conversation": CONVERSATION_ID,
        "prompted": True,
        "subagent_tasks": [],
    }
    usage = {"context": 12, "five_hour": None, "seven_day": None, "model": None}
    records = {
        "@cdeck_state": "working:1700000000.000000",
        "@cdeck_conversation": CONVERSATION_ID,
        "@cdeck_record": base64.b64encode(json.dumps(record).encode()).decode(),
        "@cdeck_usage": json.dumps(usage, separators=(",", ":")),
    }
    tmux_ok(
        tmux,
        *("new-session", "-d", "-s", name, "-c", str(directory), "--"),
        *(str(tmux.claude), "--settings", json.dumps(settings)),
        *(";", "set-option", "-p", *target, "@cdeck_claude", str(task_id)),
        *(";", "set-option", "-p", *target, "remain-on-exit", "on"),
        *(w for n, v in records.items() for w in (";", "set-option", *target, n, v)),
        *(";", "set-hook", *target, "after-kill-pane", close),
        *(";", "set-hook", *target, "window-unlinked", close),
    )
    pane = tmux_ok(tmux, "display-message", "-p", *target, "#{pane_id}")
    died = f"kill-pane -t {pane} ; if-shell -F '1' 'kill-session -t ={name}'"
    tmux_ok(tmux, "set-hook", "-p", "-t", pane, "pane-died", died)
    return StandIn(directory)


def own_value(tmux: Tmux, pane: str, option: str) -> str:
    """The option as set on the pane itself."""
    return tmux_ok(tmux, "show-options", "-pqv", "-t", pane, option)


def test_an_earlier_session_stays_listed_and_has_its_records_moved_onto_its_pane(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    wait_until(lambda: tmux.session_names() == ["mine"])
    launched_by_an_earlier_version(tmux, tmp_path)
    pane = agent_pane(tmux)
    host = tmux.host()

    [live] = host.live_sessions()

    assert live.reported is not None and live.reported.state == "working"
    assert (live.conversation_id, figures(live.usage)[0]) == (CONVERSATION_ID, 12)
    assert int(live.started_at.timestamp()) == created(tmux, "task-1")
    assert own_value(tmux, pane, "@cdeck_state") == "working:1700000000.000000"
    assert own_value(tmux, pane, "@cdeck_started") == str(created(tmux, "task-1"))
    assert host.attach_command(1) == f"tmux -L {tmux.socket} attach -t '=task-1'"

    move_agent(tmux)

    [after] = host.live_sessions()
    assert replace(after, moved_to=None) == live


def test_a_report_of_an_earlier_session_puts_even_an_unchanged_state_onto_the_pane(
    tmux: Tmux, tmp_path: Path
) -> None:
    session = launched_by_an_earlier_version(tmux, tmp_path)
    pane = agent_pane(tmux)

    # It changes the record and leaves the Session working.
    session.report(shell_started("b7x2", **SUBAGENT))

    assert own_value(tmux, pane, "@cdeck_state") == "working:1700000000.000000"


def session_value(tmux: Tmux, session: str, option: str) -> str:
    """The option as set on the tmux session itself."""
    return tmux_ok(tmux, "show-options", "-qv", "-t", f"={session}:", option)


def test_an_earlier_session_moved_before_it_was_listed_keeps_its_records(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    launched_by_an_earlier_version(tmux, tmp_path)
    added = add_pane(tmux, "task-1")
    # What was left there is not to be taken from a pane that is active in the leftover, as that
    # of another Task's Agent is, nor from where the Agent now is.
    tmux_ok(tmux, "set-option", "-p", "-t", added, "@cdeck_state", "ready:1800000000.000000")
    tmux_ok(tmux, "select-pane", "-t", added)
    tmux_ok(tmux, "set-option", "-t", "=mine:", "@cdeck_state", "ready:1900000000.000000")
    # Longer than tmux takes in one command, and with what it or a config file could act on.
    record = "r" * 40_000
    given = f"set-option -t =task-1: @cdeck_record {record}\n"
    assert tmux.run("source-file", "-", input=given).returncode == 0
    usage = {"context": 12, "five_hour": None, "seven_day": None, "model": "a #{pid} 'b';"}
    encoded = json.dumps(usage, separators=(",", ":")).replace(" ", "\\u0020")
    tmux_ok(tmux, "set-option", "-t", "=task-1:", "@cdeck_usage", encoded)
    started = created(tmux, "task-1")
    pane = move_agent(tmux)
    host = tmux.host()

    [live] = host.live_sessions()

    assert live.reported is not None and live.reported.state == "working"
    assert (live.conversation_id, figures(live.usage)[0]) == (CONVERSATION_ID, 12)
    assert live.usage is not None and live.usage.model == "a #{pid} 'b';"
    assert int(live.started_at.timestamp()) == started
    assert own_value(tmux, pane, "@cdeck_record") == record
    assert own_value(tmux, pane, "@cdeck_usage") == session_value(tmux, "task-1", "@cdeck_usage")
    # Its leftover is known for cdeck's by its hooks: Stop closes it.
    host.stop(1)
    assert tmux.session_names() == ["mine"]


def test_an_earlier_session_whose_tmux_session_is_gone_takes_no_others_records(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    launched_by_an_earlier_version(tmux, tmp_path)
    tmux_ok(tmux, "set-option", "-t", "=mine:", "@cdeck_state", "ready:1700000000.000000")
    move_agent(tmux)  # all there was, so `task-1` and what it held are gone

    [live] = tmux.host().live_sessions()

    assert (live.reported, live.conversation_id, live.usage) == (None, None, None)


def test_an_earlier_sessions_leftover_is_renamed_by_the_next_launch(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    launched_by_an_earlier_version(tmux, tmp_path)
    added = add_pane(tmux, "task-1")
    pane = agent_pane(tmux)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TMUX_PANE", panes_of(tmux, "mine")[0])
        tmux_ok(tmux, "kill-pane", "-t", pane)
    host = tmux.host()

    host.launch(1, str(tmp_path), new())

    assert panes_of(tmux, "task-1-left") == [added]
    assert tmux_ok(tmux, "show-hooks", "-t", "=task-1-left:") == ""
    assert live_ids(host) == [1]


def test_an_earlier_session_that_was_moved_gets_no_second_one_to_end_as_it_exits(
    tmux: Tmux, tmp_path: Path
) -> None:
    users_session(tmux)
    launched_by_an_earlier_version(tmux, tmp_path)
    move_agent(tmux)
    host = tmux.host()

    with pytest.raises(SessionHostError, match="already has a live Session"):
        host.launch(1, str(tmp_path), new())

    tmux.let_claude_exit()
    wait_until(lambda: live_ids(host) == [])
    assert tmux.session_names() == ["mine"]


def test_reports_follow_an_earlier_session_that_is_moved(tmux: Tmux, tmp_path: Path) -> None:
    users_session(tmux)
    session = launched_by_an_earlier_version(tmux, tmp_path)
    host = tmux.host()
    host.live_sessions()
    move_agent(tmux)

    session.report(turn_ended())

    [live] = host.live_sessions()
    assert live.reported is not None and live.reported.state == "ready"
