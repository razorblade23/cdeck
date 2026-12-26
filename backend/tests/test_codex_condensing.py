"""The call with which the Codex adapter condenses an exchange into a Handoff note.

A stand-in script takes the place of `codex`, so Codex is never run and no model is asked.
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread

import pytest
from test_sync_timer import wait_until

from cdeck.agents.codex.condensing import CodexCondenser
from cdeck.session_errors import CondensingUnfinished, SessionHostError
from cdeck.session_host import Exchange

pytestmark = pytest.mark.heavy

NOTE = "The parser is done.\nNext: wire it up."


def codex_that(tmp_path: Path, body: str) -> str:
    """A stand-in `codex` that runs this Python, in which `here` is its own directory and `out` is
    the file `-o` names.
    """
    path = tmp_path / "stand-in" / "codex"
    path.parent.mkdir(exist_ok=True)
    imports = "import json, os, signal, sys, time\nfrom pathlib import Path\n"
    setup = "here = Path(__file__).parent\nout = sys.argv[sys.argv.index('-o') + 1]\n"
    path.write_text(f"#!{sys.executable}\n{imports}{setup}{body}\n")
    path.chmod(0o755)
    return str(path)


def writing(tmp_path: Path, note: str) -> str:
    return codex_that(tmp_path, f"sys.stdin.read()\nPath(out).write_text({note!r})")


RECORDING = f"""
given = sys.stdin.read()
(here / "record.json").write_text(json.dumps({{
    "argv": sys.argv[1:], "stdin": given, "cwd": os.getcwd(), "out": out}}))
Path(out).write_text({NOTE!r})
"""


def condenser(tmp_path: Path, codex: str, **options: object) -> CodexCondenser:
    return CodexCondenser(codex_command=codex, directory=tmp_path / "exchanges", **options)


def exchange(prompt: str = "fix the parser", reply: str = "Fixed. Next: tests.") -> Exchange:
    now = datetime.now(UTC)
    return Exchange(1, prompt, reply, now, now, "0" * 32)


def recorded(tmp_path: Path, given: Exchange, model: str = "gpt-6-luna") -> dict:
    codex = codex_that(tmp_path, RECORDING)
    condenser(tmp_path, codex).condense(given, model)
    return json.loads((tmp_path / "stand-in" / "record.json").read_text())


def test_the_note_is_what_codex_writes_to_its_output_file(tmp_path: Path) -> None:
    assert condenser(tmp_path, writing(tmp_path, NOTE + "\n")).condense(exchange(), "m") == NOTE


def test_codex_is_asked_for_a_call_that_leaves_no_trace(tmp_path: Path) -> None:
    run = recorded(tmp_path, exchange(), "gpt-6-luna")

    argv = run["argv"]
    assert argv[:-2] == [
        "exec",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--skip-git-repo-check",
        *("--disable", "hooks"),
        *("-m", "gpt-6-luna"),
        *("-c", 'model_reasoning_effort="low"'),
    ]
    assert argv[-2] == "-o"
    # Read from standard input, and written where cdeck can then remove it.
    assert not Path(run["out"]).exists()
    assert run["cwd"] == str(tmp_path / "exchanges")


def test_the_exchange_is_given_on_standard_input_and_in_no_argument(tmp_path: Path) -> None:
    run = recorded(tmp_path, exchange("fix the PARSER é", "Fixed.\nNext: TESTS ✓"))

    assert "fix the PARSER é" in run["stdin"]
    assert "Fixed.\nNext: TESTS ✓" in run["stdin"]
    assert not [word for word in run["argv"] if "PARSER" in word or "TESTS" in word]


def test_codex_is_told_to_claim_nothing_the_exchange_does_not_show(tmp_path: Path) -> None:
    run = recorded(tmp_path, exchange())

    assert "do not say that anything was not asked" in run["stdin"]


def test_only_the_start_of_a_long_prompt_and_the_end_of_a_long_reply_are_sent(
    tmp_path: Path,
) -> None:
    run = recorded(tmp_path, exchange("P" * 20_000 + "TAILMARK", "HEADMARK" + "R" * 20_000))

    assert run["stdin"].count("P") < 9000 and "TAILMARK" not in run["stdin"]
    assert run["stdin"].count("R") < 9000 and "HEADMARK" not in run["stdin"]


def test_the_note_is_held_to_two_short_lines(tmp_path: Path) -> None:
    long = "x" * 500
    codex = writing(tmp_path, f"\n one \n\n{long}\nthree\n")

    note = condenser(tmp_path, codex).condense(exchange(), "m")

    assert note.splitlines() == ["one", "x" * 200]


@pytest.mark.parametrize("written", ["", "  \n"], ids=["empty", "blank"])
def test_an_empty_note_is_a_failure(tmp_path: Path, written: str) -> None:
    with pytest.raises(SessionHostError, match="Codex"):
        condenser(tmp_path, writing(tmp_path, written)).condense(exchange(), "m")


def test_a_call_that_writes_no_file_is_a_failure(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, "sys.stdin.read()\nprint('a note on stdout')")

    with pytest.raises(SessionHostError, match="Codex") as raised:
        condenser(tmp_path, codex).condense(exchange(), "m")

    assert not isinstance(raised.value, CondensingUnfinished)


def test_a_call_that_exits_in_error_gives_no_note_and_says_why(tmp_path: Path) -> None:
    codex = codex_that(
        tmp_path,
        "Path(out).write_text('half'); print('not logged in', file=sys.stderr); sys.exit(1)",
    )

    with pytest.raises(SessionHostError, match="not logged in") as raised:
        condenser(tmp_path, codex).condense(exchange(), "m")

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
    with pytest.raises(CondensingUnfinished):
        condenser(tmp_path, codex_that(tmp_path, ending)).condense(exchange(), "m")


# Starts a process of its own, writes down both ids and each signal it is sent, then stays. As
# Codex does on SIGINT it exits with 1 at once, unless it is deaf to it.
STAYING = """
import subprocess
def note(number, frame):
    with open(here / "signals.txt", "a") as f:
        f.write(signal.Signals(number).name + "\\n")
    if not {deaf}:
        sys.exit(1)
for number in (signal.SIGINT, signal.SIGTERM):
    signal.signal(number, note)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
(here / "pids.tmp").write_text(f"{{os.getpid()}} {{child.pid}}")
(here / "pids.tmp").rename(here / "pids")
time.sleep(60)
"""


def gone(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):
        return True


@pytest.mark.parametrize("deaf", [False, True], ids=["heeding-sigint", "ignoring-sigint"])
def test_a_call_told_to_stop_is_cut_short_with_sigint(tmp_path: Path, deaf: bool) -> None:
    condensing = condenser(tmp_path, codex_that(tmp_path, STAYING.format(deaf=deaf)))
    stop = Event()
    raised: list[Exception] = []

    def call() -> None:
        try:
            condensing.condense(exchange(), "m", stop)
        except Exception as error:
            raised.append(error)

    thread = Thread(target=call, daemon=True)
    thread.start()
    wait_until((tmp_path / "stand-in" / "pids").exists)

    stop.set()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert [type(error) for error in raised] == [CondensingUnfinished]
    assert (tmp_path / "stand-in" / "signals.txt").read_text().split()[0] == "SIGINT"
    pids = [int(word) for word in (tmp_path / "stand-in" / "pids").read_text().split()]
    wait_until(lambda: all(map(gone, pids)), seconds=5)


def test_a_call_that_takes_too_long_fails_and_is_ended(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, "time.sleep(60)")

    with pytest.raises(SessionHostError, match="Codex did not answer") as raised:
        condenser(tmp_path, codex, timeout_seconds=0.5).condense(exchange(), "m")

    assert not isinstance(raised.value, CondensingUnfinished)


def test_no_call_is_made_once_told_to_stop(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, RECORDING)
    stop = Event()
    stop.set()

    with pytest.raises(CondensingUnfinished):
        condenser(tmp_path, codex).condense(exchange(), "m", stop)

    assert not (tmp_path / "stand-in" / "record.json").exists()


def test_a_signal_to_cdecks_process_group_does_not_reach_the_call(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, "sys.stdin.read()\nPath(out).write_text(str(os.getpgrp()))")

    assert condenser(tmp_path, codex).condense(exchange(), "m") != str(os.getpgrp())


@pytest.mark.parametrize("codex", ["no-such-codex", "not-executable"])
def test_a_codex_that_cannot_be_run_gives_no_note(tmp_path: Path, codex: str) -> None:
    if codex == "not-executable":
        codex = writing(tmp_path, "note")
        os.chmod(codex, 0o644)

    with pytest.raises(SessionHostError):
        condenser(tmp_path, codex).condense(exchange(), "m")
