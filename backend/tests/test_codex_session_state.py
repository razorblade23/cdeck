"""A Codex Session's state and conversation: the hooks it is launched with, run by a stand-in
`codex` in a real tmux server on recorded Codex payloads, to what the Session host lists.
"""

import ast
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from hook_events import (
    Session,
    codex_event,
    codex_permission_asked,
    codex_prompt_submitted,
    codex_tool,
    codex_turn_ended,
)
from test_sync_timer import wait_until
from tmux_server import CONVERSATION_ID, Tmux, project_dir

import cdeck
from cdeck.agents.codex import session_hook

PACKAGE = Path(os.path.abspath(cdeck.__file__)).parent
HOOK = PACKAGE / "agents" / "codex" / "session_hook.py"


@pytest.fixture
def codex(tmux: Tmux, tmp_path: Path) -> Session:
    return Session(tmux, project_dir(tmp_path), codex=True)


def interrupted() -> dict:
    return codex_event("Interrupt", turn_id="t1")


def test_a_codex_session_has_reported_nothing_until_its_first_prompt(codex: Session) -> None:
    assert codex.state() is None
    assert codex.listed().conversation_id is None


def test_a_prompt_makes_the_session_work_and_records_its_conversation(codex: Session) -> None:
    codex.report(codex_prompt_submitted())

    assert codex.state() == "working"
    assert codex.listed().conversation_id == CONVERSATION_ID


def test_the_end_of_a_turn_makes_it_ready_and_keeps_the_conversation(codex: Session) -> None:
    codex.report(codex_prompt_submitted(), codex_turn_ended())

    assert codex.state() == "ready"
    assert codex.listed().conversation_id == CONVERSATION_ID


def test_an_interrupted_turn_is_ready_though_codex_reports_no_stop(codex: Session) -> None:
    codex.report(codex_prompt_submitted(), interrupted())

    assert codex.state() == "ready"


def test_a_permission_request_needs_input_until_the_tool_runs(codex: Session) -> None:
    codex.report(codex_prompt_submitted(), codex_tool("PreToolUse"), codex_permission_asked())
    assert codex.state() == "needs_input"

    codex.report(codex_tool("PostToolUse"))
    assert codex.state() == "working"


def test_a_permission_request_is_cleared_by_a_pre_tool_use_too(codex: Session) -> None:
    codex.report(codex_prompt_submitted(), codex_permission_asked())
    assert codex.state() == "needs_input"

    codex.report(codex_tool("PreToolUse"))
    assert codex.state() == "working"


def test_a_denied_permission_request_is_ready_once_the_turn_ends(codex: Session) -> None:
    codex.report(codex_prompt_submitted(), codex_permission_asked(), codex_turn_ended())

    assert codex.state() == "ready"


def test_a_new_conversation_replaces_the_one_reported(codex: Session) -> None:
    other = "99999999-9999-4999-8999-999999999999"
    codex.report(codex_prompt_submitted(), codex_turn_ended())

    codex.report({**codex_prompt_submitted(), "session_id": other})

    assert codex.listed().conversation_id == other


def test_the_time_of_a_state_stays_while_the_state_does(codex: Session) -> None:
    codex.report(codex_prompt_submitted())
    before = codex.listed().reported
    codex.report(codex_tool("PreToolUse"), codex_tool("PostToolUse"))

    assert codex.listed().reported == before


def test_a_failed_hook_tells_codex_nothing(codex: Session) -> None:
    # An event with no usable id, and a tmux that is gone: Codex still sees success and no output.
    outcomes = codex.send(codex_event("UserPromptSubmit", session_id=None))
    wait_until(outcomes.exists)
    assert all(
        o == {"status": 0, "stdout": "", "stderr": ""} for o in json.loads(outcomes.read_text())
    )


@pytest.mark.heavy
@pytest.mark.parametrize("given", ["not json", "[]", "null", ""])
def test_the_hook_program_ends_in_success_and_silence_whatever_it_is_given(
    tmp_path: Path, given: str
) -> None:
    ran = subprocess.run(
        [sys.executable, "-I", "-S", str(HOOK), "/no/such/tmux"],
        input=given,
        capture_output=True,
        text=True,
        env={},
    )

    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


@pytest.mark.heavy
def test_outside_a_session_the_hook_does_nothing(tmp_path: Path) -> None:
    ran = subprocess.run(
        [sys.executable, "-I", "-S", str(HOOK), "/no/such/tmux"],
        input=json.dumps(codex_prompt_submitted()),
        capture_output=True,
        text=True,
        env={},
    )

    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


def test_the_hook_imports_only_the_standard_library() -> None:
    imported = set()
    for node in ast.walk(ast.parse(HOOK.read_text())):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            assert node.module is not None
            if node.module != "cdeck.agents":  # the package form, which a Session never runs
                imported.add(node.module.split(".")[0])

    assert imported <= sys.stdlib_module_names | {"reporting"}


def test_the_launch_passes_one_hook_per_event_and_the_trust_bypass(
    tmux: Tmux, tmp_path: Path
) -> None:
    Session(tmux, project_dir(tmp_path), codex=True)
    argv = tmux.record()["argv"]

    assert "--dangerously-bypass-hook-trust" in argv
    hooks = [word for at, word in enumerate(argv) if argv[at - 1] == "-c" and "hooks." in word]
    assert len(hooks) == len(session_hook.EVENTS)
    settings = tmux.settings()["hooks"]
    assert set(settings) == set(session_hook.EVENTS)
    for event in session_hook.EVENTS:
        [group] = settings[event]
        [hook] = group["hooks"]
        # Codex clamps an Interrupt hook to 3 s and warns at every launch when given more.
        assert hook["type"] == "command" and hook["timeout"] == (3 if event == "Interrupt" else 10)
        command = shlex.split(hook["command"])
        assert command[:4] == [sys.executable, "-I", "-S", str(HOOK)]
        assert hook["command"].endswith(" >/dev/null 2>&1 || :")


def test_the_end_of_a_turn_saves_the_exchange_with_the_prompt_that_was_sent(codex: Session) -> None:
    codex.report(codex_prompt_submitted("fix the parser"), codex_turn_ended("Fixed. Next: tests."))

    codex.host.stop(1)
    [exchange] = codex.host.ended_exchanges()
    assert (exchange.task_id, exchange.prompt, exchange.reply) == (
        1,
        "fix the parser",
        "Fixed. Next: tests.",
    )


def test_an_interrupted_turn_leaves_the_exchange_before_it(codex: Session) -> None:
    codex.report(codex_prompt_submitted("first"), codex_turn_ended("first done"))
    codex.report(codex_prompt_submitted("second"), interrupted())

    codex.host.stop(1)
    [exchange] = codex.host.ended_exchanges()
    assert (exchange.prompt, exchange.reply) == ("first", "first done")


def test_a_turn_with_no_reply_saves_no_exchange(codex: Session) -> None:
    codex.report(codex_prompt_submitted(), codex_event("Stop", turn_id="t1"))

    codex.host.stop(1)
    assert list(codex.host.ended_exchanges()) == []
