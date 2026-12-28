"""The Agents cdeck can drive, by key, each with the adapters it has and what it says of itself.

Every adapter is optional for an Agent (ADR-0030): one that can't be built to the standard of its
ADR is left out, and code that needs it fails with `AgentLacks`.
"""

import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from cdeck.agents.claude_code.condensing import ClaudeCodeCondenser
from cdeck.agents.claude_code.launching import ClaudeCodeLauncher
from cdeck.agents.claude_code.prompts import is_background_report, is_same_prompt
from cdeck.agents.claude_code.skill_listing import ClaudeCodeSkillLister
from cdeck.agents.claude_code.stepping import ClaudeCodeStepAdapter
from cdeck.agents.codex.condensing import CodexCondenser
from cdeck.agents.codex.launching import CodexLauncher, codex_is_ready
from cdeck.agents.codex.skill_listing import CodexSkillLister
from cdeck.agents.codex.stepping import CodexStepAdapter
from cdeck.agents.condenser import Condenser
from cdeck.agents.launcher import ConversationNamingLauncher, Launcher
from cdeck.agents.skill_lister import SkillLister
from cdeck.agents.step_adapter import StepAdapter
from cdeck.board.errors import RuleViolation
from cdeck.config import Settings

CLAUDE_CODE = "claude-code"
CODEX = "codex"
# How long what was found of whether an Agent is installed is kept, so that a logout or an
# uninstall is noticed without a restart and a look at the Agents does not run a program each time.
INSTALLED_CACHE_SECONDS = 45.0
# Claude Code's models, which need no Settings: what Workflow files are checked against.
CLAUDE_CODE_MODELS = ClaudeCodeLauncher.models


if TYPE_CHECKING:  # for the type check alone: `new_conversation_id` is looked for by name

    def _names_conversations(launcher: ClaudeCodeLauncher) -> ConversationNamingLauncher:
        return launcher


def cached(
    check: Callable[[], bool], seconds: float = INSTALLED_CACHE_SECONDS
) -> Callable[[], bool]:
    """`check`, asked at most once in `seconds`: until then, what it said last."""
    lock = threading.Lock()
    found: list[tuple[float, bool]] = []

    def cached_check() -> bool:
        with lock:
            now = time.monotonic()
            if not found or now - found[0][0] >= seconds:
                found[:] = [(now, check())]
            return found[0][1]

    return cached_check


class AgentLacks(RuleViolation):
    """Something was asked of an Agent that has no adapter for it."""

    def __init__(self, agent: str, adapter: str) -> None:
        super().__init__(
            "agent_lacks", f"{agent} does not support this: it has no {adapter}.", agent=agent
        )


@dataclass(frozen=True)
class ContinueFreshSupport:
    """How cdeck clears an Agent's conversation and keeps a half-typed draft, and tells the prompts
    the Agent reports from one another (ADR-0072).
    """

    clear_command: str  # the prompt that begins a new conversation, such as `/clear`
    stash_keys: tuple[str, ...]  # the tmux keys that put a draft aside until the next prompt
    # Given a text cdeck typed and a prompt the Agent reported, whether they are the same.
    is_same_prompt: Callable[[str, str], bool]
    # Whether the Agent sent the prompt it reported by itself, as background work had finished.
    is_background_report: Callable[[str], bool]


@dataclass(frozen=True)
class Agent:
    key: str  # what is stored and named in files, such as `claude-code`
    display_name: str  # what messages call it
    newline_keys: tuple[str, ...]  # the tmux keys that type a newline into its prompt
    skill_prefix: str  # what a skill's name follows when invoked, such as `/`
    # Whether it can be launched now: a fixed answer, or a check made when it is asked.
    installed: bool | Callable[[], bool]
    launcher: Launcher | None = None
    skill_lister: SkillLister | None = None
    condenser: Condenser | None = None
    step_adapter: StepAdapter | None = None
    continue_fresh: ContinueFreshSupport | None = None  # None if it doesn't support Continue fresh

    def is_installed(self) -> bool:
        return self.installed() if callable(self.installed) else self.installed

    def require_launcher(self) -> Launcher:
        if self.launcher is None:
            raise AgentLacks(self.display_name, "launcher")
        return self.launcher

    def require_skill_lister(self) -> SkillLister:
        if self.skill_lister is None:
            raise AgentLacks(self.display_name, "skill lister")
        return self.skill_lister

    def require_condenser(self) -> Condenser:
        if self.condenser is None:
            raise AgentLacks(self.display_name, "condenser")
        return self.condenser

    def require_step_adapter(self) -> StepAdapter:
        if self.step_adapter is None:
            raise AgentLacks(self.display_name, "step adapter")
        return self.step_adapter


def claude_code_agent(settings: Settings, **adapters: object) -> Agent:
    """Claude Code with all four adapters, any of which `adapters` replaces (for tests)."""
    agent = Agent(
        key=CLAUDE_CODE,
        display_name=ClaudeCodeLauncher.display_name,
        newline_keys=("Escape", "Enter"),
        skill_prefix="/",
        installed=lambda: shutil.which("claude") is not None,  # its login is not checked
        launcher=ClaudeCodeLauncher(claude_args=settings.claude_args),
        skill_lister=ClaudeCodeSkillLister(),
        condenser=ClaudeCodeCondenser(),
        step_adapter=ClaudeCodeStepAdapter(),
        continue_fresh=ContinueFreshSupport(
            clear_command="/clear",
            stash_keys=("C-s",),
            is_same_prompt=is_same_prompt,
            is_background_report=is_background_report,
        ),
    )
    return replace(agent, **adapters)  # type: ignore[arg-type]


def codex_agent(settings: Settings, **adapters: object) -> Agent:
    """Codex, with a launcher, a condenser, a skill lister and a step adapter, any of which
    `adapters` replaces (for tests). It is installed once `codex` is found and logged in.
    """
    agent = Agent(
        key=CODEX,
        display_name=CodexLauncher.display_name,
        newline_keys=("C-j",),  # tmux's `S-Enter` submits the prompt instead
        skill_prefix="$",
        installed=cached(codex_is_ready),
        launcher=CodexLauncher(codex_args=settings.codex_args),
        condenser=CodexCondenser(),
        skill_lister=CodexSkillLister(),
        step_adapter=CodexStepAdapter(),
    )
    return replace(agent, **adapters)  # type: ignore[arg-type]
