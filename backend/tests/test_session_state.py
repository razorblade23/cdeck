"""Session state, from the hooks a Session is launched with to what the Session host reports.

The stand-in `claude` runs the hook commands it was given through `--settings`, fed with events
like those recorded from Claude Code, in a real tmux on a private socket.
"""

import json
import os
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from test_session_host import CONVERSATION_ID, Tmux, new, project_dir, tmux
from test_sync_timer import wait_until

from cdeck.session_host import LiveSession

__all__ = ["tmux"]  # the fixture, shared with the Session host's other tests


def event(name: str, **fields: Any) -> dict[str, Any]:
    """An event as Claude Code gives it to a hook."""
    return {
        "session_id": CONVERSATION_ID,
        "transcript_path": f"/home/me/.claude/projects/p/{CONVERSATION_ID}.jsonl",
        "cwd": "/home/me/p",
        "hook_event_name": name,
        **fields,
    }


def session_start(source: str = "startup") -> dict[str, Any]:
    return event("SessionStart", source=source, model="claude-opus-4")


def prompt_submitted(prompt: str = "go on") -> dict[str, Any]:
    return event("UserPromptSubmit", permission_mode="default", prompt=prompt)


def turn_ended(**fields: Any) -> dict[str, Any]:
    """Claude Code's `Stop` event."""
    return event("Stop", stop_hook_active=False, background_tasks=[], **fields)


class StandIn:
    """A running stand-in `claude`, which the test has report events."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory  # its working directory

    def report(self, *events: dict[str, Any], at_once: bool = False) -> None:
        """Have Claude Code report the events, each after the last one's hooks have ended unless
        `at_once`. Every event's hook must run, succeed and print nothing.
        """
        outcomes = self.send(*events, at_once=at_once)
        wait_until(outcomes.exists)
        assert json.loads(outcomes.read_text()) == [SILENT_SUCCESS] * len(events)

    def send(self, *events: dict[str, Any], at_once: bool = False) -> Path:
        """Ask for the events to be reported, and return where the outcomes will appear."""
        request = self.directory / f"{uuid.uuid4().hex}.events"
        draft = request.with_suffix(".draft")
        draft.write_text(json.dumps({"events": events, "at_once": at_once}))
        draft.rename(request)
        return request.with_suffix(".outcomes")


class Session(StandIn):
    """A launched Session."""

    def __init__(self, tmux: Tmux, directory: Path, task_id: int = 1) -> None:
        super().__init__(directory)
        self.task_id = task_id
        self.host = tmux.host()
        self.host.launch(task_id, str(directory), new())

    def listed(self) -> LiveSession:
        [found] = [s for s in self.host.live_sessions() if s.task_id == self.task_id]
        return found

    def state(self) -> str | None:
        reported = self.listed().reported
        return None if reported is None else reported.state


SILENT_SUCCESS = {"status": 0, "stdout": "", "stderr": ""}


@pytest.fixture
def session(tmux: Tmux, tmp_path: Path) -> Session:
    return Session(tmux, project_dir(tmp_path))


def test_a_session_that_has_reported_nothing_has_no_state(session: Session) -> None:
    assert session.listed().reported is None


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", "something-new"])
def test_a_session_that_starts_a_conversation_is_ready(session: Session, source: str) -> None:
    session.report(session_start(source))

    assert session.state() == "ready"


def test_a_sent_prompt_puts_the_session_to_work_until_the_turn_ends(session: Session) -> None:
    session.report(session_start(), prompt_submitted())
    assert session.state() == "working"

    session.report(turn_ended())
    assert session.state() == "ready"

    session.report(prompt_submitted())
    assert session.state() == "working"


def test_a_first_report_of_a_prompt_or_of_a_turns_end_is_enough(tmux: Tmux, tmp_path: Path) -> None:
    prompted = Session(tmux, project_dir(tmp_path, "one"), 1)
    ended = Session(tmux, project_dir(tmp_path, "two"), 2)

    prompted.report(prompt_submitted())
    ended.report(turn_ended())

    assert (prompted.state(), ended.state()) == ("working", "ready")


@pytest.mark.parametrize("before", [[], [prompt_submitted()]], ids=["no-record", "working"])
def test_compaction_says_nothing_of_the_state(
    session: Session, before: list[dict[str, Any]]
) -> None:
    session.report(*before)
    reported = session.listed().reported

    session.report(session_start("compact"))

    assert session.listed().reported == reported


def test_a_turn_that_ends_for_another_agent_leaves_the_session_working(session: Session) -> None:
    session.report(prompt_submitted())

    session.report(turn_ended(agent_id="a1b2c3", agent_type="general-purpose"))

    assert session.state() == "working"


def test_the_time_is_of_when_the_state_began_and_changes_only_with_it(session: Session) -> None:
    def reported(*events: dict[str, Any]) -> tuple[datetime, datetime, datetime]:
        """Report the events. Returns when that began, the state's time after it, and when it
        ended.
        """
        before = datetime.now(UTC)
        session.report(*events)
        return before, session.listed().reported.since, datetime.now(UTC)

    before, ready_since, after = reported(session_start())
    assert before <= ready_since <= after

    # Still ready, whatever says so again.
    _, since, _ = reported(turn_ended(), session_start("resume"))
    assert since == ready_since

    before, working_since, after = reported(prompt_submitted())
    assert before <= working_since <= after

    _, since, _ = reported(prompt_submitted("and another thing"))
    assert since == working_since

    before, since, after = reported(turn_ended())
    assert before <= since <= after


def test_the_state_is_found_again_by_a_new_host(tmux: Tmux, session: Session) -> None:
    session.report(session_start())
    seen = tmux.host().live_sessions()

    # While no cdeck is running, as far as the hooks can tell.
    session.report(prompt_submitted())

    [found] = tmux.host().live_sessions()
    assert found.reported.state == "working"
    assert found.reported.since > seen[0].reported.since


def test_the_state_goes_with_the_session(session: Session) -> None:
    session.report(prompt_submitted())

    session.host.stop(session.task_id)
    assert session.host.live_sessions() == []
    session.host.launch(session.task_id, str(session.directory), new())

    assert session.listed().reported is None


def test_each_session_has_a_state_of_its_own(tmux: Tmux, tmp_path: Path) -> None:
    one = Session(tmux, project_dir(tmp_path, "one"), 1)
    twelve = Session(tmux, project_dir(tmp_path, "twelve"), 12)

    one.report(prompt_submitted())

    assert (one.state(), twelve.state()) == ("working", None)


def test_hooks_running_at_once_leave_one_state_with_one_beginning(session: Session) -> None:
    session.report(session_start())
    seen = {session.listed().reported}

    outcomes = session.send(*[prompt_submitted() for _ in range(40)], at_once=True)

    def look() -> bool:
        seen.add(session.listed().reported)
        return outcomes.exists()

    wait_until(look)
    seen.add(session.listed().reported)
    assert json.loads(outcomes.read_text()) == [SILENT_SUCCESS] * 40
    # Ready until the first hook has had its turn. The others then find the Session at work, and
    # leave the time as it is.
    assert sorted(reported.state for reported in seen) == ["ready", "working"]


def test_the_hooks_are_commands_that_claude_code_gives_5_seconds(
    tmux: Tmux, session: Session
) -> None:
    hooks = [
        hook
        for groups in tmux.settings()["hooks"].values()
        for group in groups
        for hook in group["hooks"]
    ]

    assert hooks
    assert {(hook["type"], hook["timeout"]) for hook in hooks} == {("command", 5)}


def run_stand_in(tmux: Tmux, directory: Path) -> list[str]:
    """The command that runs a stand-in with cdeck's hooks, as another launch of it was given
    them, but outside any launch of cdeck's.
    """
    settings = json.dumps(tmux.settings())
    return ["env", "-C", str(directory), str(tmux.claude), "--settings", settings]


@pytest.mark.parametrize("name", ["mine", "task-7"])
def test_a_hook_writes_nothing_to_a_session_that_is_not_cdecks(
    tmux: Tmux, tmp_path: Path, session: Session, name: str
) -> None:
    outside = StandIn(project_dir(tmp_path, "outside"))
    command = run_stand_in(tmux, outside.directory)
    assert tmux.run("new-session", "-d", "-s", name, "--", *command).returncode == 0
    options = tmux.run("show-options", "-t", f"={name}:").stdout

    outside.report(session_start(), prompt_submitted(), turn_ended())

    assert tmux.run("show-options", "-t", f"={name}:").stdout == options
    assert [(s.task_id, s.reported) for s in session.host.live_sessions()] == [(1, None)]


def test_a_hook_writes_nothing_once_claude_is_in_a_session_of_the_users(
    tmux: Tmux, session: Session
) -> None:
    session.report(prompt_submitted())
    assert tmux.run("new-session", "-d", "-s", "mine", "sleep", "30").returncode == 0
    split = tmux.run("split-window", "-d", "-t", "=task-1:", "sleep", "30")
    assert split.returncode == 0
    claude = tmux.run("list-panes", "-t", "=task-1:", "-F", "#{pane_id}").stdout.split()[0]
    assert tmux.run("join-pane", "-d", "-s", claude, "-t", "=mine:").returncode == 0
    options = [tmux.run("show-options", "-t", f"={name}:").stdout for name in ("mine", "task-1")]

    session.report(turn_ended())

    assert options == [
        tmux.run("show-options", "-t", f"={name}:").stdout for name in ("mine", "task-1")
    ]


@pytest.mark.parametrize(
    "environment",
    [{}, {"TMUX": "/nowhere/socket,1,0", "TMUX_PANE": "%0"}],
    ids=["outside-tmux", "tmux-gone"],
)
def test_a_hook_succeeds_silently_where_it_can_record_nothing(
    tmux: Tmux, tmp_path: Path, session: Session, environment: dict[str, str]
) -> None:
    # The user's default server, which a bare `tmux` would find: its pane is not to be touched.
    default = ["tmux", "-f", str(tmux.config)]
    subprocess.run([*default, "new-session", "-d", "-s", "task-1", "sleep", "30"], check=True)
    outside = StandIn(project_dir(tmp_path, "outside"))
    process = subprocess.Popen(
        run_stand_in(tmux, outside.directory), env={**os.environ, **environment}
    )
    try:
        outside.report(session_start(), prompt_submitted(), turn_ended())

        shown = subprocess.run([*default, "show-options", "-t", "=task-1:"], capture_output=True)
        assert shown.returncode == 0 and shown.stdout == b""
        assert session.listed().reported is None
    finally:
        tmux.let_claude_exit()
        process.wait(timeout=10)
        subprocess.run([*default, "kill-server"], check=True)
