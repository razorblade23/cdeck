"""The Claude Code adapter's launching: the command that runs `claude` in a Session, with the
settings that have it report on the Session through the adapter's hook and status line programs.
"""

import json
import shlex
import sys
from itertools import pairwise
from uuid import uuid4

from cdeck.agents.claude_code import session_hook, session_status_line
from cdeck.agents.claude_code.program import find_claude
from cdeck.agents.claude_code.session_status_line import SETTING_SOURCES
from cdeck.agents.launcher import (
    AgentCommand,
    Conversation,
    Launch,
    ModelChoice,
    ResumedConversation,
)
from cdeck.agents.reporting import ExchangeDestination
from cdeck.session_errors import SessionHostError

# Linux refuses to run a program with a longer argument.
MAX_ARGUMENT_BYTES = 131_071
# How long Claude Code lets a hook run.
HOOK_TIMEOUT_SECONDS = 5
# For 24-bit colour, Claude Code has to be told that the terminal has it, which tmux does not
# say, and that it is not to keep to 256 colours under tmux. Set for Claude Code's own process,
# these reach it alone, not the other panes the user adds to the Session.
COLOUR_ENVIRONMENT = {"COLORTERM": "truecolor", "CLAUDE_CODE_TMUX_TRUECOLOR": "1"}
# Claude Code's fullscreen renderer cuts wide tables and code blocks off, to be scrolled sideways
# with a mouse, which a phone can't do. With "0" it wraps them, as it did before 2.1.354.
HORIZONTAL_SCROLL = "CLAUDE_CODE_HORIZONTAL_SCROLL"


class ClaudeCodeLauncher:
    """Launches `claude`, run as `claude_command`. `claude_args` is a string of extra `claude`
    arguments, split as a shell would split it but run by none. A `--settings` among them is
    combined with cdeck's own. A `--model` among them is replaced by a launch's model, if it has
    one.
    """

    display_name = "Claude Code"
    max_prompt_bytes = MAX_ARGUMENT_BYTES  # the prompt is passed as one argument
    # `claude --model` aliases, which follow the latest model of each.
    models = (
        ModelChoice("opus", "Opus"),
        ModelChoice("sonnet", "Sonnet"),
        ModelChoice("haiku", "Haiku"),
    )

    def __init__(self, *, claude_args: str = "", claude_command: str = "claude") -> None:
        self._claude_command = claude_command
        self._claude_args = shlex.split(claude_args)

    def new_conversation_id(self) -> str:
        return str(uuid4())  # `claude --session-id` takes only a UUID

    def skill_invocation(self, skill: str) -> str:
        return f"/{skill} "

    def shows_stashed_draft(self, screen: str) -> bool:
        # Its notice stands on the line above the prompt's top border, for as long as it holds
        # the draft. A narrow pane cuts short the other notices on that line first (2.1.358).
        return any(
            "draft stashed" in above and below.startswith("──")
            for above, below in pairwise(screen.splitlines())
        )

    def command(self, launch: Launch) -> AgentCommand:
        claude = find_claude(self._claude_command)
        given, claude_args = _take_option(self._claude_args, "--settings")
        model_args: list[str] = []
        if launch.model is not None:
            _, claude_args = _take_option(claude_args, "--model")
            # Before the user's, which may hold a `--` that would make it no option.
            model_args = ["--model", launch.model]
        sources = _setting_sources(claude_args)
        settings = _launch_settings(launch, given, sources)
        if given is not None and not session_status_line.is_inline(given):
            # Not as an argument, which other users could read: the file may hold secrets.
            settings = launch.save_settings(settings)
        argv = [
            claude,
            *("--settings", settings),
            *_conversation_args(launch.conversation),
            *model_args,
            *claude_args,
        ]
        _check_arguments(argv)
        environment = dict(COLOUR_ENVIRONMENT)
        if HORIZONTAL_SCROLL not in launch.environment:  # else the user has chosen
            environment[HORIZONTAL_SCROLL] = "0"
        return AgentCommand(argv, environment)


def _conversation_args(conversation: Conversation) -> list[str]:
    """The arguments that have `claude` begin or continue the conversation."""
    if isinstance(conversation, ResumedConversation):
        return ["--resume", conversation.id]
    # The prompt comes before the extra arguments, as some of their options take every word after.
    prompt = [] if conversation.prompt is None else [conversation.prompt]
    assert conversation.id is not None, "cdeck makes Claude Code's conversation ids"
    return ["--session-id", conversation.id, *prompt]


def _take_option(claude_args: list[str], option: str) -> tuple[str | None, list[str]]:
    """The value of the option among the arguments, None if it has none, and the other arguments.
    Claude Code heeds only the last `--settings` or `--model` it is given, so cdeck's must be the
    only one.
    """
    found, others = None, []
    words = iter(claude_args)
    for word in words:
        if word == "--":  # no options after this
            others += [word, *words]
        elif word == option:
            value = next(words, None)
            if value is None:
                others.append(word)  # for `claude` to refuse
            else:
                found = value
        elif word.startswith(f"{option}="):
            found = word.removeprefix(f"{option}=")
        else:
            others.append(word)
    return found, others


def _setting_sources(claude_args: list[str]) -> list[str]:
    """The settings files the arguments have `claude` load."""
    given, _ = _take_option(claude_args, "--setting-sources")
    if given is None:
        return list(SETTING_SOURCES)
    return [source.strip() for source in given.split(",") if source.strip() in SETTING_SOURCES]


def _launch_settings(launch: Launch, given: str | None, sources: list[str]) -> str:
    """The settings, for `claude --settings`, that have Claude Code report to cdeck's hook and
    status line command, added to those `given` in a `--settings` of the user's. Hooks add to the
    user's own and replace none. The status line command replaces the user's, so it runs that in
    turn, and takes its other options.

    Raises SessionHostError if the user's can't be read or added to.
    """
    settings: dict = {}
    if given is not None:
        try:
            settings = session_status_line.read_settings(given, launch.working_dir)
        except (OSError, ValueError) as error:
            raise _settings_failure(str(error)) from error
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict) or not all(
        isinstance(hooks.get(event, []), list) for event in session_hook.EVENTS
    ):
        raise _settings_failure("Its hooks are not in the form Claude Code takes.")
    hook = {"type": "command", "command": _hook_command(launch.tmux, launch.destination)}
    hook["timeout"] = HOOK_TIMEOUT_SECONDS
    for event in session_hook.EVENTS:
        hooks[event] = [*hooks.get(event, []), {"hooks": [hook]}]
    users_status_line = session_status_line.user_status_line(
        launch.working_dir, sources, given or "", launch.environment
    )
    command = _status_line_command(launch.tmux, launch.working_dir, sources, given or "")
    settings["statusLine"] = {**(users_status_line or {}), "type": "command", "command": command}
    return json.dumps(settings)


def _settings_failure(why: str) -> SessionHostError:
    return SessionHostError(f"Could not add to the --settings in CDECK_CLAUDE_ARGS: {why}")


def _hook_command(tmux: str, destination: ExchangeDestination) -> str:
    # Run by path, without site packages: quick, and sure to be found. Whatever goes wrong, even
    # with the interpreter, Claude Code sees success and is given no output, some of which it
    # would pass to Claude.
    run = [sys.executable, "-I", "-S", session_hook.__file__, tmux, *map(str, destination)]
    return f"{shlex.join(run)} >/dev/null 2>&1 || :"


def _status_line_command(tmux: str, working_dir: str, sources: list[str], given: str) -> str:
    run = [sys.executable, "-I", "-S", session_status_line.__file__]
    run += [tmux, working_dir, ",".join(sources), given]
    # `exec`, so that what Claude Code cancels is the program itself, and then the user's.
    return f"exec {shlex.join(run)}"


def _check_arguments(argv: list[str]) -> None:
    """Refuse what the operating system could not pass to `claude`."""
    for word in argv:
        if "\0" in word:
            raise SessionHostError("The text for claude holds a NUL character.")
        size = len(word.encode("utf-8", "surrogateescape"))
        if size > MAX_ARGUMENT_BYTES:
            raise SessionHostError(
                f"The text for claude is too long: {size} bytes, "
                f"where at most {MAX_ARGUMENT_BYTES} can be passed."
            )
