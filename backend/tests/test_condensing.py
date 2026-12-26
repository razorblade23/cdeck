"""The call with which the Claude Code adapter condenses an exchange into a Handoff note.

A stand-in script takes the place of `claude`, so Claude is never run and no model is asked.
"""

import json
import os
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_handoff_notes import read_note
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task

from cdeck.agents.claude_code.condensing import ClaudeCodeCondenser
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_errors import CondensingUnfinished, SessionHostError
from cdeck.session_host import Exchange

pytestmark = pytest.mark.heavy

NOTE = "The parser is done.\nNext: wire it up."


def claude_that(tmp_path: Path, body: str) -> str:
    """A stand-in `claude` that runs this Python, in which `here` is its own directory."""
    path = tmp_path / "stand-in" / "claude"
    path.parent.mkdir(exist_ok=True)
    imports = "import json, os, signal, sys, time\nfrom pathlib import Path\n"
    path.write_text(f"#!{sys.executable}\n{imports}here = Path(__file__).parent\n{body}\n")
    path.chmod(0o755)
    return str(path)


def printing(tmp_path: Path, output: str) -> str:
    """A stand-in that reads what it is given, then prints this and exits successfully."""
    written = output.encode()
    return claude_that(tmp_path, f"sys.stdin.buffer.read()\nsys.stdout.buffer.write({written!r})")


# Writes down what it was run with and given, then prints a note.
RECORDING = f"""
given = sys.stdin.buffer.read().decode()
(here / "record.json").write_text(json.dumps({{"argv": sys.argv[1:], "stdin": given}}))
print({NOTE!r})
"""


def condenser(tmp_path: Path, claude: str, **options: object) -> ClaudeCodeCondenser:
    directory = tmp_path / "exchanges"
    return ClaudeCodeCondenser(claude_command=claude, directory=directory, **options)


def exchange(prompt: str = "fix the parser", reply: str = "Fixed. Next: tests.") -> Exchange:
    now = datetime.now(UTC)
    return Exchange(1, prompt, reply, now, now, "0" * 32)


def recorded(tmp_path: Path, given: Exchange, model: str = "haiku") -> dict:
    """What the stand-in was run with and given to condense the exchange."""
    claude = claude_that(tmp_path, RECORDING)
    condenser(tmp_path, claude).condense(given, model)
    return json.loads((tmp_path / "stand-in" / "record.json").read_text())


def test_the_note_is_what_claude_prints(tmp_path: Path) -> None:
    condensing = condenser(tmp_path, printing(tmp_path, NOTE + "\n"))

    assert condensing.condense(exchange(), "haiku") == NOTE


def test_the_exchange_is_given_on_standard_input_and_in_no_argument(tmp_path: Path) -> None:
    run = recorded(tmp_path, exchange("fix the PARSER é", "Fixed.\nNext: TESTS ✓"))

    assert "fix the PARSER é" in run["stdin"]
    assert "Fixed.\nNext: TESTS ✓" in run["stdin"]
    assert not [word for word in run["argv"] if "PARSER" in word or "TESTS" in word]


@pytest.mark.parametrize("model", ["haiku", "claude-sonnet-5-5"])
def test_claude_is_asked_for_a_call_that_leaves_no_trace(tmp_path: Path, model: str) -> None:
    # What #82 found to run no hooks, use no tools, save no session and use the chosen model.
    run = recorded(tmp_path, exchange(), model)

    argv = run["argv"]
    assert argv[:-1] == [
        "-p",
        "--safe-mode",
        "--no-session-persistence",
        *("--tools", ""),
        *("--model", model),
        "--system-prompt",
    ]
    assert "two" in argv[-1]  # the instructions


def test_claude_is_told_to_claim_nothing_the_exchange_does_not_show(tmp_path: Path) -> None:
    run = recorded(tmp_path, exchange())

    assert "do not say that anything was not asked" in run["argv"][-1]


def test_only_the_start_of_a_long_prompt_and_the_end_of_a_long_reply_are_sent(
    tmp_path: Path,
) -> None:
    prompt = "A" + "é" * 7998 + "Z" + "~" * 200_000
    reply = "~" * 200_000 + "B" + "ü" * 7998 + "Y"

    run = recorded(tmp_path, exchange(prompt, reply))

    assert "A" + "é" * 7998 + "Z" in run["stdin"]
    assert "B" + "ü" * 7998 + "Y" in run["stdin"]
    assert "~" not in run["stdin"]


@pytest.mark.parametrize(
    ("output", "note"),
    [
        ("Done.", "Done."),
        ("\n  Done.  \r\n\r\n   Next: tests.\n\n", "Done.\nNext: tests."),
        ("Done.\nNext: tests.\nThen: the docs.\nBye.", "Done.\nNext: tests."),
        ("x" * 201 + "\n" + "é" * 600, "x" * 200 + "\n" + "é" * 200),
        ("x" * 199 + " yz", "x" * 199),
    ],
    ids=["one-line", "blank-lines", "too-many-lines", "too-long-lines", "cut-at-a-space"],
)
def test_the_note_is_held_to_two_short_lines(tmp_path: Path, output: str, note: str) -> None:
    condensing = condenser(tmp_path, printing(tmp_path, output))

    assert condensing.condense(exchange(), "haiku") == note


def test_output_that_is_not_utf_8_is_replaced(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, r"sys.stdout.buffer.write(b'odd \xff byte')")

    assert condenser(tmp_path, claude).condense(exchange(), "haiku") == "odd � byte"


@pytest.mark.parametrize("output", ["", " \n\n \t\n"], ids=["nothing", "blank"])
def test_an_empty_answer_is_a_failure(tmp_path: Path, output: str) -> None:
    with pytest.raises(SessionHostError):
        condenser(tmp_path, printing(tmp_path, output)).condense(exchange(), "haiku")


@pytest.mark.parametrize(
    "ending",
    [
        # As with an invalid ANTHROPIC_API_KEY: the error is printed on standard output.
        "print('Invalid API key · Fix external API key'); sys.exit(1)",
        "print('half a note', flush=True); os.kill(os.getpid(), signal.SIGKILL)",
        "sys.exit(2)",  # without reading what it was given
    ],
    ids=["error-on-stdout", "killed", "at-once"],
)
def test_a_call_that_does_not_succeed_gives_no_note(tmp_path: Path, ending: str) -> None:
    claude = claude_that(tmp_path, ending)

    with pytest.raises(SessionHostError) as raised:
        condenser(tmp_path, claude).condense(exchange(reply="y" * 200_000), "haiku")

    assert "Claude Code" in str(raised.value)
    assert not isinstance(raised.value, CondensingUnfinished)


@pytest.mark.parametrize(
    "ending",
    [
        *(
            f"signal.signal(signal.{name}, signal.SIG_DFL); os.kill(os.getpid(), signal.{name})"
            for name in ("SIGTERM", "SIGINT", "SIGHUP")
        ),
        *(f"sys.exit({status})" for status in (143, 130, 129)),
    ],
    ids=["term", "int", "hup", "exit-143", "exit-130", "exit-129"],
)
def test_a_call_ended_by_a_termination_signal_is_unfinished(tmp_path: Path, ending: str) -> None:
    # As when systemd tells cdeck and the call to stop at once, and the call is first to end.
    claude = claude_that(tmp_path, ending)

    with pytest.raises(CondensingUnfinished):
        condenser(tmp_path, claude).condense(exchange(), "haiku")


# Starts a process of its own, as `claude` may, writes down both ids, then stays. Neither heeds
# SIGTERM if `{deaf}`.
STAYING = """
import subprocess
if {deaf}:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
(here / "pids.tmp").write_text(f"{{os.getpid()}} {{child.pid}}")
(here / "pids.tmp").rename(here / "pids")
time.sleep(60)
"""


def gone(pid: int) -> bool:
    """Whether the process has ended, if perhaps its parent has yet to hear of it."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):  # the latter if reaped once the file is open
        return True


def all_gone(tmp_path: Path) -> None:
    pids = [int(word) for word in (tmp_path / "stand-in" / "pids").read_text().split()]
    wait_until(lambda: all(map(gone, pids)), seconds=5)


def test_a_call_that_takes_too_long_fails_and_all_it_started_is_ended(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, STAYING.format(deaf=False))

    # On a loaded machine a call can time out before the stand-in has written down what it
    # started, which leaves nothing to look for: then call again, allowing longer.
    for timeout_seconds in (1.0, 4.0, 16.0):
        began = time.monotonic()

        with pytest.raises(SessionHostError, match=f"{timeout_seconds} s") as raised:
            condenser(tmp_path, claude, timeout_seconds=timeout_seconds).condense(
                exchange(), "haiku"
            )

        assert not isinstance(raised.value, CondensingUnfinished)
        assert timeout_seconds <= time.monotonic() - began < timeout_seconds + 9
        if (tmp_path / "stand-in" / "pids").exists():
            break
    else:
        pytest.fail("every call timed out before the stand-in had written its pids file")

    all_gone(tmp_path)


@pytest.mark.parametrize("deaf", [False, True], ids=["heeding-sigterm", "ignoring-sigterm"])
def test_a_call_told_to_stop_is_unfinished_and_all_it_started_is_ended(
    tmp_path: Path, deaf: bool
) -> None:
    condensing = condenser(tmp_path, claude_that(tmp_path, STAYING.format(deaf=deaf)))
    stop = Event()
    raised: list[Exception] = []

    def call() -> None:
        try:
            condensing.condense(exchange(), "haiku", stop)
        except Exception as error:
            raised.append(error)

    thread = Thread(target=call, daemon=True)
    thread.start()
    wait_until((tmp_path / "stand-in" / "pids").exists)

    stop.set()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert [type(error) for error in raised] == [CondensingUnfinished]
    all_gone(tmp_path)


def test_no_call_is_made_once_told_to_stop(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, RECORDING)
    stop = Event()
    stop.set()

    with pytest.raises(CondensingUnfinished):
        condenser(tmp_path, claude).condense(exchange(), "haiku", stop)

    assert not (tmp_path / "stand-in" / "record.json").exists()


def test_a_signal_to_cdecks_process_group_does_not_reach_the_call(tmp_path: Path) -> None:
    # Such as Ctrl+C in cdeck's terminal, which must not make a failed call of one under way.
    claude = claude_that(tmp_path, "print(os.getpgrp())")

    assert condenser(tmp_path, claude).condense(exchange(), "haiku") != str(os.getpgrp())


@pytest.mark.parametrize("claude", ["no-such-claude", "not-executable"])
def test_a_claude_that_cannot_be_run_gives_no_note(tmp_path: Path, claude: str) -> None:
    if claude == "not-executable":
        claude = claude_that(tmp_path, "print('note')")
        os.chmod(claude, 0o644)

    with pytest.raises(SessionHostError):
        condenser(tmp_path, claude).condense(exchange(), "haiku")


def test_a_call_needs_nothing_to_have_been_saved_and_no_tmux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As for an exchange handed over before a restart, with tmux gone since.
    shutil.rmtree(tmp_path / "exchanges", ignore_errors=True)
    monkeypatch.setenv("PATH", "")
    condensing = condenser(tmp_path, printing(tmp_path, NOTE))

    assert condensing.condense(exchange(), "haiku") == NOTE


def test_the_app_condenses_with_claude_code_unless_given_another_condenser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = claude_that(tmp_path, RECORDING + "(here / 'cwd').write_text(os.getcwd())")
    monkeypatch.setenv("PATH", str(Path(claude).parent))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    settings = Settings(
        database_url="sqlite://",
        frontend_dist=tmp_path / "no-dist",
        session_watch_interval_seconds=0.01,
        claude_args="--permission-mode plan",  # for Sessions, and no part of condensing
    )
    session_host = FakeSessionHost()

    with TestClient(create_app(settings, session_host=session_host)) as client:
        task = make_task(client, make_project(client, tmp_path)["id"])
        session_host.leave_exchange(task["id"], "half way")
        wait_until(lambda: not session_host.ended_exchanges())

        assert read_note(client, task["id"])["text"] == NOTE

    run = json.loads((tmp_path / "stand-in" / "record.json").read_text())
    assert "--permission-mode" not in run["argv"]
    ran_in = (tmp_path / "stand-in" / "cwd").read_text()
    assert ran_in == str(tmp_path / "data" / "cdeck" / "exchanges")
