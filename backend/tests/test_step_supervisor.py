"""The supervisor of an Agent step's Attempt (ADR-0019, ADR-0015), apart from any Agent: it is
run as cdeck runs it, as a program of its own, with an adapter that does only what the test says.
"""

import ast
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from cdeck.agents import supervisor
from cdeck.workflows import extending, records

pytestmark = pytest.mark.heavy

ADAPTER = Path(__file__).with_name("stand_in_adapter.py")
PYTHON = sys.executable


def python(script: str) -> list[str]:
    return [PYTHON, "-c", script]


def supervised(directory: Path, request: dict[str, Any], timeout: float = 30) -> dict[str, Any]:
    """Run an Attempt to its end, apart from the test as cdeck runs it, and return its outcome."""
    request = {"limits": {"minutes": 1}, **request}
    directory.mkdir(parents=True, exist_ok=True)
    records.write_request(directory, request)
    records.start_supervisor(directory, str(ADAPTER))
    deadline = time.monotonic() + timeout
    while (outcome := records.read_json(directory, "outcome.json")) is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)
    return outcome


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"


def test_the_supervisor_runs_the_command_and_keeps_its_record_in_the_attempts_directory(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    command = python(
        "import sys; print(sys.stdin.read().upper()); print('second', flush=True); "
        "print('oops', file=sys.stderr)"
    )

    outcome = supervised(directory, {"argv": command, "stdin": "hello"})

    assert outcome["result"] == "succeeded"
    assert outcome["facts"] == {"lines": 2, "exit_code": 0, "stderr": "oops"}
    assert (directory / "raw.jsonl").read_text() == "HELLO\nsecond\n"
    assert [e["text"] for e in records.read_events(directory)] == ["HELLO", "second"]
    assert all("at" in e for e in records.read_events(directory))
    status = records.read_json(directory, "status.json")
    assert status is not None
    assert (status["format"], status["exit_code"]) == (1, 0)
    assert status["pid"] != os.getpid()
    assert (directory / "request.json").is_file()


HOLDS_STDIN = (
    "import select, sys, time\n"
    "print(sys.stdin.readline().strip(), flush=True)\n"
    "time.sleep(0.4)\n"
    "waiting = select.select([sys.stdin], [], [], 0.3)[0]\n"  # readable only at EOF or on data
    "print('closed too soon' if waiting else 'held open', flush=True)\n"
    "print('RESULT', flush=True)\n"
    "print('closed' if sys.stdin.read() == '' else 'data', flush=True)\n"
)


def test_stdin_stays_open_until_the_adapter_says_a_result_was_reported_then_closes(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    request = {"argv": python(HOLDS_STDIN), "stdin": "hello\n", "close_stdin_on": "turn_result"}

    outcome = supervised(directory, request)

    assert outcome["result"] == "succeeded"
    raw = (directory / "raw.jsonl").read_text().splitlines()
    assert raw == ["hello", "held open", "RESULT", "closed"]
    kinds = [
        json.loads(line)["kind"] for line in (directory / "events.jsonl").read_text().splitlines()
    ]
    assert kinds == ["text", "text", "turn_result", "text"]


def test_without_a_close_event_the_adapter_names_stdin_closes_after_what_it_was_given(
    tmp_path: Path,
) -> None:
    command = python("import sys; print(sys.stdin.read().upper())")

    outcome = supervised(tmp_path / "attempt", {"argv": command, "stdin": "hello\n"})

    assert outcome["result"] == "succeeded"


def test_the_supervisor_is_a_process_of_its_own_session_that_cdeck_may_leave_behind(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_request(
        directory, {"limits": {"minutes": 1}, "argv": python("import time; time.sleep(5)")}
    )

    pid = records.start_supervisor(directory, str(ADAPTER))

    assert os.getsid(pid) != os.getsid(0)
    assert records.supervisor_alive(pid, directory)
    assert not records.supervisor_alive(pid, tmp_path / "another-attempt")
    # Nor one whose path only begins the same, as an old record's may a newer one's.
    assert not records.supervisor_alive(pid, directory.with_name(directory.name[:-1]))
    (directory / "cancel").write_text("")
    while records.read_json(directory, "outcome.json") is None:
        time.sleep(0.02)
    while records.supervisor_alive(pid, directory):
        records.reap_children()
        time.sleep(0.02)


def start_sleeping_supervisor(directory: Path) -> int:
    records.write_request(
        directory, {"limits": {"minutes": 1}, "argv": python("import time; time.sleep(30)")}
    )
    return records.start_supervisor(directory, str(ADAPTER))


def unreadable_arguments(monkeypatch: pytest.MonkeyPatch, pid: int) -> None:
    """Have the process's command line read empty, as it may just after the process starts."""
    read_bytes = Path.read_bytes
    command_line = Path(f"/proc/{pid}/cmdline")
    monkeypatch.setattr(
        Path, "read_bytes", lambda path: b"" if path == command_line else read_bytes(path)
    )


def test_a_supervisor_just_started_is_alive_before_its_arguments_can_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "attempt"
    pid = start_sleeping_supervisor(directory)
    unreadable_arguments(monkeypatch, pid)

    records.reap_children()

    assert records.supervisor_alive(pid, directory)
    # Its process id is not another Attempt's supervisor, though cdeck started that one too.
    other = tmp_path / "another-attempt"
    start_sleeping_supervisor(other)
    assert not records.supervisor_alive(pid, other)


@pytest.mark.parametrize("reaped_first", [False, True])
def test_a_supervisor_that_has_ended_is_dead(tmp_path: Path, reaped_first: bool) -> None:
    directory = tmp_path / "attempt"
    pid = start_sleeping_supervisor(directory)
    os.kill(pid, signal.SIGKILL)
    os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)  # it has ended, and is yet to be reaped
    if reaped_first:
        records.reap_children()

    assert not records.supervisor_alive(pid, directory)


def test_a_supervisor_an_earlier_cdeck_started_is_known_by_its_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "attempt"
    pid = start_sleeping_supervisor(directory)
    monkeypatch.setattr(records, "_children", [])  # as in a cdeck that came up since

    deadline = time.monotonic() + 10
    while not records.supervisor_alive(pid, directory):
        assert time.monotonic() < deadline, "not known by its command line"
        time.sleep(0.02)
    assert not records.supervisor_alive(pid, tmp_path / "another-attempt")


def test_a_step_over_its_time_limit_is_ended_with_everything_it_started(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"
    child = tmp_path / "child.pid"
    command = python(
        "import subprocess, sys, time\n"
        f"p = subprocess.Popen(['sleep', '60']); open({str(child)!r}, 'w').write(str(p.pid))\n"
        "print('started', flush=True); time.sleep(60)"
    )

    started = time.monotonic()
    outcome = supervised(directory, {"argv": command, "limits": {"minutes": 0.02}})

    assert outcome["reason"] == "time_limit"
    assert time.monotonic() - started < 15
    time.sleep(0.2)
    assert not alive(int(child.read_text()))


def test_a_cancel_file_ends_the_step_which_is_how_it_works_after_a_restart(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_request(
        directory,
        {
            "limits": {"minutes": 5},
            "argv": python("print('up', flush=True); import time; time.sleep(60)"),
        },
    )
    records.start_supervisor(directory, str(ADAPTER))
    while not records.read_events(directory):
        time.sleep(0.02)

    (directory / "cancel").write_text("")

    while (outcome := records.read_json(directory, "outcome.json")) is None:
        time.sleep(0.02)
    assert outcome["reason"] == "cancelled"
    records.reap_children()


@pytest.mark.parametrize(
    ("ignored", "exit_code"),
    [
        ((), -2),  # SIGINT, the Agent's gentle signal, is enough
        (("SIGINT",), -15),  # else SIGTERM
        (("SIGINT", "SIGTERM"), -9),  # else SIGKILL
    ],
)
def test_a_step_is_ended_in_stages_gentle_signal_then_term_then_kill(
    tmp_path: Path, ignored: tuple[str, ...], exit_code: int
) -> None:
    ignores = "".join(f"signal.signal(signal.{name}, signal.SIG_IGN)\n" for name in ignored)
    command = python(
        "import signal, time\n"
        "signal.signal(signal.SIGINT, signal.default_int_handler)\n"
        + ignores
        + "print('up', flush=True)\ntime.sleep(60)"
    )

    outcome = supervised(
        tmp_path / "attempt", {"argv": command, "limits": {"minutes": 0.02}}, timeout=30
    )

    assert outcome["reason"] == "time_limit"
    assert outcome["facts"]["exit_code"] == exit_code


def test_an_event_that_says_stop_ends_the_step_at_once(tmp_path: Path) -> None:
    command = python("print('STOP now', flush=True); import time; time.sleep(60)")

    started = time.monotonic()
    outcome = supervised(tmp_path / "attempt", {"argv": command})

    assert (outcome["reason"], outcome["result"]) == ("stopped", "failed")
    assert time.monotonic() - started < 15


def test_a_line_that_cannot_be_read_becomes_a_note_and_the_step_goes_on(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"

    outcome = supervised(directory, {"argv": python("print('unreadable'); print('fine')")})

    assert outcome["result"] == "succeeded"
    events = records.read_events(directory)
    assert [e["kind"] for e in events] == ["note", "text"]


def test_what_a_step_left_behind_is_cleaned_only_if_empty(tmp_path: Path) -> None:
    empty, full = tmp_path / ".gitconfig", tmp_path / ".mcp.json"
    empty.write_text("")
    full.write_text("{}")

    supervised(
        tmp_path / "attempt",
        {
            "argv": python("pass"),
            "cleanup_empty_files": [str(empty), str(full), str(tmp_path / "missing")],
        },
    )

    assert not empty.exists()
    assert full.read_text() == "{}"


def recorded_temporary(directory: Path) -> Path:
    status = records.read_json(directory, "status.json")
    assert status is not None
    return Path(status["temporary_directory"])


def test_the_step_gets_a_private_temporary_directory_that_is_recorded_while_it_runs_and_gone_after(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    go = tmp_path / "go"
    script = (
        "import os, pathlib, time\n"
        "pathlib.Path(os.environ['STEP_TMP'], 'file').write_text('x')\n"
        f"while not os.path.exists({str(go)!r}): time.sleep(0.02)\n"
    )
    directory.mkdir()
    records.write_request(directory, {"limits": {"minutes": 1}, "argv": python(script)})
    records.start_supervisor(directory, str(ADAPTER))
    deadline = time.monotonic() + 30
    while True:
        status = records.read_json(directory, "status.json") or {}
        temporary = Path(status.get("temporary_directory", "/nowhere"))
        if (temporary / "file").exists():
            break
        assert time.monotonic() < deadline, "the step never ran"
        time.sleep(0.02)

    assert temporary.name.startswith(supervisor.TEMPORARY_PREFIX)
    assert temporary.stat().st_mode & 0o777 == 0o700
    assert records.read_json(directory, "outcome.json") is None
    go.write_text("")
    while records.read_json(directory, "outcome.json") is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)

    assert not temporary.exists()


def test_the_step_gets_a_private_cache_directory_in_its_temporary_one(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"
    seen = tmp_path / "seen"
    script = (
        "import os, pathlib\n"
        "cache = pathlib.Path(os.environ['STEP_TMP'], 'cache')\n"
        f"pathlib.Path({str(seen)!r}).write_text(oct(cache.stat().st_mode & 0o777))\n"
    )

    outcome = supervised(directory, {"argv": python(script)})

    assert outcome["result"] == "succeeded"
    assert seen.read_text() == "0o700"


def test_the_caches_a_step_is_given_exist_before_it_starts(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"
    seen = tmp_path / "seen"
    script = (
        "import os, pathlib\n"
        "cache = pathlib.Path(os.environ['STEP_TMP'], 'cache')\n"
        "found = [(cache / p).is_dir() for p in ('npm', 'cargo', 'go/mod')]\n"
        f"pathlib.Path({str(seen)!r}).write_text(str(found))\n"
    )
    grants = {"caches": {"CARGO_HOME": "cargo", "GOMODCACHE": "go/mod"}}

    outcome = supervised(directory, {"argv": python(script), "grants": grants})

    assert outcome["result"] == "succeeded"
    assert seen.read_text() == "[True, True, True]"


def test_the_temporary_directory_is_gone_before_the_outcome_is_written(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"

    outcome = supervised(directory, {"argv": python("pass")})

    assert outcome["result"] == "succeeded"
    assert not recorded_temporary(directory).exists()


def test_a_step_that_cannot_be_built_or_run_leaves_no_temporary_directory(tmp_path: Path) -> None:
    supervised(tmp_path / "one", {"fail_build": True, "argv": []})
    supervised(tmp_path / "two", {"argv": [str(tmp_path / "no-such-program")]})

    for name in ("one", "two"):
        assert recorded_temporary(tmp_path / name).name.startswith(supervisor.TEMPORARY_PREFIX)
        assert not recorded_temporary(tmp_path / name).exists()


def test_a_temporary_directory_that_cannot_be_made_fails_the_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> str:
        raise OSError("No space left on device")

    monkeypatch.setattr(supervisor.tempfile, "mkdtemp", refuse)
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_request(directory, {"argv": python("pass")})

    supervisor.run(str(directory), str(ADAPTER))

    outcome = records.read_json(directory, "outcome.json")
    assert outcome is not None and outcome["result"] == "failed"
    assert "The step could not be set up: No space left on device" in outcome["message"]


def test_a_step_that_cannot_be_built_or_run_fails_with_the_reason(tmp_path: Path) -> None:
    unbuildable = supervised(tmp_path / "one", {"fail_build": True, "argv": []})
    unrunnable = supervised(tmp_path / "two", {"argv": [str(tmp_path / "no-such-program")]})

    for outcome in (unbuildable, unrunnable):
        assert (outcome["result"], outcome["reason"]) == ("failed", "error_result")
    assert "no way to build this" in unbuildable["message"]
    assert "could not be run" in unrunnable["message"]


def test_the_outcome_is_the_last_file_written_and_whole(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"

    supervised(directory, {"argv": python("print('x')")})

    assert not (directory / "outcome.json.tmp").exists()
    assert json.loads((directory / "outcome.json").read_text())["format"] == 1
    status = records.read_json(directory, "status.json")
    assert status is not None and status["exit_code"] == 0


def test_the_supervisor_knows_no_agent_and_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(supervisor.__file__).read_text())
    imported = {
        alias.name.split(".")[0]
        if isinstance(node, ast.Import)
        else (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in (node.names if isinstance(node, ast.Import) else [node])
    }
    assert imported <= set(sys.stdlib_module_names)
    assert "claude" not in Path(supervisor.__file__).read_text().lower()


ECHOES_ONE_MESSAGE = (
    "import sys\n"
    "sys.stdin.readline()\n"  # the prompt
    "print('ready', flush=True)\n"
    "message = sys.stdin.readline().split(' ', 2)\n"  # MSG <id> <text>
    "print('ECHO', message[1], flush=True)\n"
    "print('RESULT', flush=True)\n"
)


def test_a_steering_file_is_written_to_standard_input_and_is_delivered_when_the_agent_echoes_it(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_request(
        directory,
        {
            "limits": {"minutes": 1},
            "argv": python(ECHOES_ONE_MESSAGE),
            "stdin": "prompt\n",
            "close_stdin_on": "turn_result",
        },
    )
    records.start_supervisor(directory, str(ADAPTER))
    deadline = time.monotonic() + 30
    while not records.takes_steering(directory):
        assert time.monotonic() < deadline
        time.sleep(0.02)

    records.write_steering(directory, "m1", "Use the helper")

    while (outcome := records.read_json(directory, "outcome.json")) is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)
    assert outcome["result"] == "succeeded"
    events = records.read_events(directory)
    steering = [(e["kind"], e["id"], e["text"]) for e in events if e["kind"].startswith("steering")]
    assert steering == [
        ("steering_sent", "m1", "Use the helper"),
        ("steering_delivered", "m1", "Use the helper"),
    ]
    kinds = [e["kind"] for e in events]
    assert kinds.index("steering_sent") < kinds.index("user_message")
    assert kinds.index("user_message") < kinds.index("steering_delivered")
    assert all("at" in e for e in events)
    assert records.steering_state(directory) == "delivered"


def steering_events(directory: Path) -> list[tuple[str, str, str]]:
    return [
        (e["kind"], e["id"], e["text"])
        for e in records.read_events(directory)
        if e["kind"].startswith("steering")
    ]


def start_steerable(directory: Path, script: str, **request: Any) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    records.write_request(
        directory,
        {
            "limits": {"minutes": 1},
            "argv": python(script),
            "stdin": "prompt\n",
            "close_stdin_on": "turn_result",
            **request,
        },
    )
    records.start_supervisor(directory, str(ADAPTER))


def outcome_of(directory: Path, timeout: float = 30) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while (outcome := records.read_json(directory, "outcome.json")) is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)
    return outcome


def wait_for(check: Any, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "it did not happen"
        time.sleep(0.02)


def raw_has(directory: Path, text: str) -> bool:
    path = directory / "raw.jsonl"
    return path.exists() and text in path.read_text()


RESULT_THEN_WAITS_FOR_EOF = (
    "import sys, time\n"
    "sys.stdin.readline()\n"  # the prompt
    "print('RESULT', flush=True)\n"
    "print('eof' if sys.stdin.read() == '' else 'data', flush=True)\n"
    "time.sleep(1.5)\n"  # the Agent is slow to exit: the Attempt runs on after stdin is closed
)


def test_a_steering_file_that_appears_once_stdin_is_closed_is_not_delivered_and_starts_nothing(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    start_steerable(directory, RESULT_THEN_WAITS_FOR_EOF)
    wait_for(lambda: raw_has(directory, "eof"))

    records.write_steering(directory, "late", "Too late")

    outcome = outcome_of(directory)
    assert outcome["result"] == "succeeded"
    assert steering_events(directory) == [("steering_not_delivered", "late", "Too late")]
    assert all("at" in e for e in records.read_events(directory))
    assert records.steering_state(directory) == "not_delivered"
    assert (directory / "raw.jsonl").read_text() == "RESULT\neof\n"  # nothing was written


def test_a_steering_file_written_while_cdeck_was_away_is_sent_once_the_supervisor_is_ready(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    # cdeck wrote it and stopped: the supervisor, detached, finds the file when it is ready.
    records.write_steering(directory, "m1", "Use the helper")

    start_steerable(directory, ECHOES_ONE_MESSAGE)

    assert outcome_of(directory)["result"] == "succeeded"
    assert steering_events(directory) == [
        ("steering_sent", "m1", "Use the helper"),
        ("steering_delivered", "m1", "Use the helper"),
    ]


TURN_ENDS_AS_THE_MESSAGE_ARRIVES = (
    "import sys\n"
    "sys.stdin.readline()\n"  # the prompt
    "print('ready', flush=True)\n"
    "message = sys.stdin.readline().split(' ', 2)\n"
    "print('RESULT', flush=True)\n"  # the turn ends before the message is taken in
    "print('ECHO', message[1], flush=True)\n"
    "print('RESULT', flush=True)\n"  # the turn the message started
    "print('eof' if sys.stdin.read() == '' else 'data', flush=True)\n"
)


def test_stdin_is_held_open_while_a_written_message_awaits_its_echo_and_closed_after(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    start_steerable(directory, TURN_ENDS_AS_THE_MESSAGE_ARRIVES)
    wait_for(lambda: raw_has(directory, "ready"))
    records.write_steering(directory, "m1", "Change course")

    assert outcome_of(directory)["result"] == "succeeded"
    kinds = [e["kind"] for e in records.read_events(directory)]
    assert kinds.count("turn_result") == 2
    assert steering_events(directory) == [
        ("steering_sent", "m1", "Change course"),
        ("steering_delivered", "m1", "Change course"),
    ]
    assert (directory / "raw.jsonl").read_text().splitlines()[-1] == "eof"


EXITS_WITHOUT_ECHOING = (
    "import sys\n"
    "sys.stdin.readline()\n"
    "print('ready', flush=True)\n"
    "sys.stdin.readline()\n"  # takes the message, never echoes it
    "print('RESULT', flush=True)\n"
)


def test_a_message_written_but_never_echoed_before_the_agent_ends_is_not_delivered(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    start_steerable(directory, EXITS_WITHOUT_ECHOING)
    wait_for(lambda: raw_has(directory, "ready"))
    records.write_steering(directory, "m1", "Unheard")

    outcome_of(directory)

    assert steering_events(directory) == [
        ("steering_sent", "m1", "Unheard"),
        ("steering_not_delivered", "m1", "Unheard"),
    ]
    assert records.steering_state(directory) == "not_delivered"


def test_a_steering_file_is_not_delivered_where_stdin_closes_right_after_the_prompt(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_steering(directory, "m1", "No way in")

    start_steerable(directory, "import sys; sys.stdin.read(); print('done')", close_stdin_on=None)

    assert outcome_of(directory)["result"] == "succeeded"
    assert steering_events(directory) == [("steering_not_delivered", "m1", "No way in")]


UNREADABLE_LINE_THEN_WAITS_FOR_EOF = (
    "import sys\n"
    "sys.stdin.readline()\n"
    "print('ready', flush=True)\n"
    "sys.stdin.readline()\n"  # takes the message
    "print('unreadable', flush=True)\n"  # the parser can't read what would have been its echo
    "print('eof' if sys.stdin.read() == '' else 'data', flush=True)\n"  # hangs unless stdin closes
)


def test_a_line_that_cannot_be_read_closes_stdin_and_ends_what_awaited_its_echo_not_delivered(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    start_steerable(directory, UNREADABLE_LINE_THEN_WAITS_FOR_EOF)
    wait_for(lambda: raw_has(directory, "ready"))
    records.write_steering(directory, "m1", "Unheard")

    outcome = outcome_of(directory, timeout=15)

    assert outcome["result"] == "succeeded"
    assert steering_events(directory) == [
        ("steering_sent", "m1", "Unheard"),
        ("steering_not_delivered", "m1", "Unheard"),
    ]
    assert (directory / "raw.jsonl").read_text().splitlines()[-1] == "eof"


def test_a_steering_file_that_vanishes_while_the_directory_is_scanned_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_steering(directory, "m1", "Gone")
    records.write_request(directory, {"limits": {"minutes": 1}, "argv": python("print('x')")})
    real_stat = os.stat

    def stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if str(path).endswith("steer-m1.json"):
            raise FileNotFoundError(path)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)

    supervisor.run(str(directory), str(ADAPTER))  # in this process, to reach its os.stat

    assert records.read_json(directory, "outcome.json") is not None


def test_an_adapter_that_polls_is_asked_while_the_step_runs_and_an_event_it_gives_can_end_it(
    tmp_path: Path,
) -> None:
    adapter = tmp_path / "adapter.py"
    adapter.write_text(
        ADAPTER.read_text()
        + """

def poll(request):
    return [{"kind": "note", "text": "enough", "stop": True, "ended_by": "token_limit"}]
"""
    )
    directory = tmp_path / "attempt"
    records.write_request(
        directory, {"limits": {"minutes": 1}, "argv": python("import time; time.sleep(60)")}
    )
    records.start_supervisor(directory, str(adapter))
    deadline = time.monotonic() + 30
    while (outcome := records.read_json(directory, "outcome.json")) is None:
        assert time.monotonic() < deadline, "no outcome"
        time.sleep(0.02)

    assert outcome["reason"] == "token_limit"
    assert any(e.get("text") == "enough" for e in records.read_events(directory))


def test_a_time_limit_file_moves_the_deadline_so_the_step_runs_past_its_old_one(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_request(
        directory,
        {
            # About 2.4 s, and the Agent needs 4 s.
            "limits": {"minutes": 0.04},
            "argv": python("import time; print('up', flush=True); time.sleep(4); print('done')"),
        },
    )
    started = time.monotonic()
    records.start_supervisor(directory, str(ADAPTER))
    wait_for(lambda: raw_has(directory, "up"))
    assert records.read_json(directory, "status.json")["extending"] is True

    extending.write_limit(directory, 0.5)

    outcome = outcome_of(directory)
    assert outcome["reason"] != "time_limit"
    assert time.monotonic() - started >= 4
    extended = [e for e in records.read_events(directory) if e["kind"] == "time_limit_extended"]
    assert [(e["minutes"], round(e["minutes_added"], 2)) for e in extended] == [(0.5, 0.46)]


def test_a_time_limit_no_later_than_the_one_it_has_is_ignored(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    records.write_request(
        directory,
        {
            "limits": {"minutes": 0.04},
            "argv": python("import time; print('up', flush=True); time.sleep(30)"),
        },
    )
    records.start_supervisor(directory, str(ADAPTER))
    wait_for(lambda: raw_has(directory, "up"))

    extending.write_limit(directory, 0.01)

    assert outcome_of(directory)["reason"] == "time_limit"
    assert not [e for e in records.read_events(directory) if e["kind"] == "time_limit_extended"]
