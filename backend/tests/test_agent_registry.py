"""The Agent registry: the app takes its Agents by key, each with adapters it may lack."""

from pathlib import Path

import pytest
from fake_condenser import FakeCondenser
from fake_launcher import FakeLauncher
from fake_session_host import FakeSessionHost
from fake_skill_lister import FakeSkillLister
from fastapi.testclient import TestClient

from cdeck.agents.claude_code.stepping import ClaudeCodeStepAdapter
from cdeck.agents.registry import (
    CLAUDE_CODE,
    Agent,
    AgentLacks,
    claude_code_agent,
    codex_agent,
)
from cdeck.board.continuation_note import PassedOn, fresh_prompt
from cdeck.config import Settings
from cdeck.main import create_app


def fake_agent(**adapters: object) -> Agent:
    return Agent(
        key=CLAUDE_CODE,
        display_name="Stand-in Agent",
        newline_keys=("C-j",),
        skill_prefix="$",
        installed=True,
        **adapters,
    )


def app_with(tmp_path: Path, agent: Agent) -> TestClient:
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    app = create_app(settings, session_host=FakeSessionHost(), agents={CLAUDE_CODE: agent})
    return TestClient(app)


def test_claude_code_is_registered_with_all_four_adapters_and_says_of_itself() -> None:
    agent = claude_code_agent(Settings())

    assert agent.key == "claude-code"
    assert agent.display_name == "Claude Code"
    assert agent.newline_keys == ("Escape", "Enter")
    assert agent.skill_prefix == "/"
    assert agent.launcher and agent.skill_lister and agent.condenser and agent.step_adapter


def test_claude_code_supports_continue_fresh_and_codex_does_not() -> None:
    claude = claude_code_agent(Settings()).continue_fresh

    assert claude is not None
    assert (claude.clear_command, claude.stash_keys) == ("/clear", ("C-s",))
    assert codex_agent(Settings()).continue_fresh is None


PASTED = '\n\n<pasted_content id="1f0b">\n{}\n</pasted_content id="1f0b">\n'
REPORT = "<task-notification>\n<task-id>b7x2</task-id>\n</task-notification>"
HAND_BACK = (
    '<agent-message from="a185a6">\n[Subagent hand-back] The report follows:\n  Done.\n'
    "</agent-message>"
)


@pytest.mark.parametrize(
    ("reported", "same"),
    [
        ("Write it.\n\n  Now.", True),
        ("Write it.\n\n  Now.\n", True),
        (PASTED.format("Write it.\n\n  Now."), True),  # as Claude Code reports a longer paste
        (PASTED.format("Write it.\n\n  Now.") + "and hurry", False),
        ("Write it.", False),
        ("", False),
    ],
)
def test_claude_code_tells_a_prompt_cdeck_typed_from_another(reported: str, same: bool) -> None:
    claude = claude_code_agent(Settings()).continue_fresh
    assert claude is not None

    assert claude.is_same_prompt("Write it.\n\n  Now.", reported) is same


def test_claude_code_tells_a_prompt_cdeck_typed_though_it_reports_it_changed() -> None:
    claude = claude_code_agent(Settings()).continue_fresh
    assert claude is not None
    typed = (
        'A\ttab,  \n\n\ncafe\u0301, \u200b手紙 🏡\n</pasted_content id="1f0b">\n<pasted_content>\n'
    )
    # As Claude Code 2.1.358 reported each of these.
    changed = (
        'A    tab,  \n\n\ncaf\u00e9, 手紙 🏡\n<\\/pasted_content id="1f0b">\n<\\pasted_content>'
    )

    assert claude.is_same_prompt(typed, changed)
    assert claude.is_same_prompt(typed, PASTED.format(changed))
    assert not claude.is_same_prompt(typed, changed + "\nand hurry")


@pytest.mark.parametrize(
    ("reported", "by_itself"),
    [
        (REPORT, True),
        (f"{REPORT}\n{REPORT}\n", True),
        (HAND_BACK, True),  # of a subagent
        (f"{HAND_BACK}\n{REPORT}", True),
        (f"{HAND_BACK}\nWhat is this?", False),
        ("<agent-messages>What is </agent-message>", False),
        (f"{REPORT}\nWhat is this?", False),
        ("What is <task-notification>?", False),
        ("go on", False),
    ],
)
def test_claude_code_tells_the_prompts_it_sends_when_background_work_finishes(
    reported: str, by_itself: bool
) -> None:
    claude = claude_code_agent(Settings()).continue_fresh
    assert claude is not None

    assert claude.is_background_report(reported) is by_itself


def test_claude_code_tells_the_prompt_with_the_note_though_it_holds_reports() -> None:
    claude = claude_code_agent(Settings()).continue_fresh
    assert claude is not None
    reports = [PassedOn(HAND_BACK, "Got it."), PassedOn(REPORT, None)]
    typed = fresh_prompt("Task: Answer the bank", "# Continuation Note\n\nGo on.", reports)

    assert claude.is_same_prompt(typed, PASTED.format(typed))
    assert not claude.is_background_report(typed)
    assert not claude.is_background_report(PASTED.format(typed))


def test_a_missing_adapter_fails_with_a_message_naming_it_and_the_agent() -> None:
    agent = fake_agent(launcher=FakeLauncher())

    assert agent.require_launcher() is agent.launcher
    with pytest.raises(AgentLacks, match="Stand-in Agent.*skill lister"):
        agent.require_skill_lister()
    with pytest.raises(AgentLacks, match="condenser"):
        agent.require_condenser()
    with pytest.raises(AgentLacks, match="step adapter"):
        agent.require_step_adapter()


def test_a_path_needing_a_missing_adapter_answers_with_a_clear_error(tmp_path: Path) -> None:
    agent = fake_agent(
        launcher=FakeLauncher(), condenser=FakeCondenser(), step_adapter=ClaudeCodeStepAdapter()
    )
    with app_with(tmp_path, agent) as client:
        response = client.post("/api/skills")

    assert response.status_code == 409
    assert response.json()["reason"] == "agent_lacks"
    assert "skill lister" in response.json()["message"]


def test_an_injected_fake_agent_is_the_one_the_app_uses(tmp_path: Path) -> None:
    lister = FakeSkillLister()
    agent = fake_agent(
        launcher=FakeLauncher(),
        condenser=FakeCondenser(),
        skill_lister=lister,
        step_adapter=ClaudeCodeStepAdapter(),
    )
    with app_with(tmp_path, agent) as client:
        assert client.post("/api/skills").status_code == 200
    assert lister.skill_listings == [None]


def test_wiring_an_agent_without_a_step_adapter_fails_at_startup_naming_it(tmp_path: Path) -> None:
    agent = fake_agent(launcher=FakeLauncher(), condenser=FakeCondenser())

    with pytest.raises(AgentLacks, match="Stand-in Agent.*step adapter"):
        app_with(tmp_path, agent)
