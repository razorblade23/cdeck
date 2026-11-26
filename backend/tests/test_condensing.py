"""The call with which the Session host condenses an exchange into a Handoff note.

A stand-in script takes the place of `claude`, so Claude is never run and no model is asked.
"""

import json
import os
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cdeck.session_host import Exchange, SessionHostError, TmuxSessionHost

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


def host(tmp_path: Path, claude: str, **options: object) -> TmuxSessionHost:
    return TmuxSessionHost(claude_command=claude, exchange_dir=tmp_path / "exchanges", **options)


def exchange(prompt: str = "fix the parser", reply: str = "Fixed. Next: tests.") -> Exchange:
    now = datetime.now(UTC)
    return Exchange(1, prompt, reply, now, now, "0" * 32)


def recorded(tmp_path: Path, given: Exchange, model: str = "haiku", **options: object) -> dict:
    """What the stand-in was run with and given to condense the exchange."""
    claude = claude_that(tmp_path, RECORDING)
    host(tmp_path, claude, **options).condense(given, model)
    return json.loads((tmp_path / "stand-in" / "record.json").read_text())


def test_the_note_is_what_claude_prints(tmp_path: Path) -> None:
    condensing = host(tmp_path, printing(tmp_path, NOTE + "\n"))

    assert condensing.condense(exchange(), "haiku") == NOTE


def test_the_exchange_is_given_on_standard_input_and_in_no_argument(tmp_path: Path) -> None:
    run = recorded(tmp_path, exchange("fix the PARSER é", "Fixed.\nNext: TESTS ✓"))

    assert "fix the PARSER é" in run["stdin"]
    assert "Fixed.\nNext: TESTS ✓" in run["stdin"]
    assert not [word for word in run["argv"] if "PARSER" in word or "TESTS" in word]


@pytest.mark.parametrize("model", ["haiku", "claude-sonnet-5-5"])
def test_claude_is_asked_for_a_call_that_leaves_no_trace(tmp_path: Path, model: str) -> None:
    # What #82 found to run no hooks, use no tools, save no session and use the chosen model. The
    # user's extra arguments for Sessions are no part of it.
    run = recorded(tmp_path, exchange(), model, claude_args="--permission-mode plan")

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
    condensing = host(tmp_path, printing(tmp_path, output))

    assert condensing.condense(exchange(), "haiku") == note


def test_output_that_is_not_utf_8_is_replaced(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, r"sys.stdout.buffer.write(b'odd \xff byte')")

    assert host(tmp_path, claude).condense(exchange(), "haiku") == "odd � byte"


@pytest.mark.parametrize("output", ["", " \n\n \t\n"], ids=["nothing", "blank"])
def test_an_empty_answer_is_a_failure(tmp_path: Path, output: str) -> None:
    with pytest.raises(SessionHostError):
        host(tmp_path, printing(tmp_path, output)).condense(exchange(), "haiku")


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
        host(tmp_path, claude).condense(exchange(reply="y" * 200_000), "haiku")

    assert "Claude Code" in str(raised.value)


def test_a_call_that_takes_too_long_fails_and_is_ended(tmp_path: Path) -> None:
    body = "(here / 'pid').write_text(str(os.getpid()))\nprint('too late', flush=True)\n"
    claude = claude_that(tmp_path, body + "time.sleep(60)")
    began = time.monotonic()

    with pytest.raises(SessionHostError, match="1.0 s"):
        host(tmp_path, claude, condense_timeout_seconds=1.0).condense(exchange(), "haiku")

    assert time.monotonic() - began < 10
    pid = int((tmp_path / "stand-in" / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_a_signal_to_cdecks_process_group_does_not_reach_the_call(tmp_path: Path) -> None:
    # Such as Ctrl+C in cdeck's terminal, which must not make a failed call of one under way.
    claude = claude_that(tmp_path, "print(os.getpgrp())")

    assert host(tmp_path, claude).condense(exchange(), "haiku") != str(os.getpgrp())


@pytest.mark.parametrize("claude", ["no-such-claude", "not-executable"])
def test_a_claude_that_cannot_be_run_gives_no_note(tmp_path: Path, claude: str) -> None:
    if claude == "not-executable":
        claude = claude_that(tmp_path, "print('note')")
        os.chmod(claude, 0o644)

    with pytest.raises(SessionHostError):
        host(tmp_path, claude).condense(exchange(), "haiku")


def test_a_call_needs_nothing_to_have_been_saved_and_no_tmux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As for an exchange handed over before a restart, with tmux gone since.
    shutil.rmtree(tmp_path / "exchanges", ignore_errors=True)
    monkeypatch.setenv("PATH", "")
    condensing = host(tmp_path, printing(tmp_path, NOTE))

    assert condensing.condense(exchange(), "haiku") == NOTE
