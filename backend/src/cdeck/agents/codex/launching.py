"""The Codex adapter's launching: the command that runs `codex` in a Session, and whether Codex
can be launched at all.
"""

import json
import shlex
import shutil
import subprocess
import sys

from cdeck.agents.codex import session_hook
from cdeck.agents.launcher import AgentCommand, Launch, ModelChoice, ResumedConversation
from cdeck.agents.reporting import ExchangeDestination
from cdeck.session_errors import SessionHostError

# Linux refuses to run a program with a longer argument.
MAX_ARGUMENT_BYTES = 131_071
# How long `codex login status` may take.
LOGIN_CHECK_SECONDS = 5.0
# How long Codex lets a hook run.
HOOK_TIMEOUT_SECONDS = 10
# Codex clamps an Interrupt hook to 3 seconds, and warns at every launch if given more.
INTERRUPT_TIMEOUT_SECONDS = 3


def codex_is_ready(command: str = "codex") -> bool:
    """Whether `codex` is on the PATH and logged in. `codex login status` only reads the stored
    login, so asking spends nothing.
    """
    codex = shutil.which(command)
    if codex is None:
        return False
    try:
        result = subprocess.run(
            [codex, "login", "status"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=LOGIN_CHECK_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


class CodexLauncher:
    """Launches `codex`, run as `codex_command`. `codex_args` is a string of extra `codex`
    arguments, split as a shell would split it but run by none.

    Any `-c` makes Codex run in embedded mode, so `--no-daemon` is given, and the Session's
    process holds its own environment, which its hooks inherit. The hooks that report on the
    Session are given as `-c` too, with `--dangerously-bypass-hook-trust`, which spares the
    dialog that asks to trust them: nothing is written to the user's Codex configuration.
    """

    display_name = "Codex"
    max_prompt_bytes = MAX_ARGUMENT_BYTES  # the prompt is passed as one argument
    models: tuple[ModelChoice, ...] = ()  # cdeck does not choose Codex's model

    def __init__(self, *, codex_args: str = "", codex_command: str = "codex") -> None:
        self._codex_command = codex_command
        self._codex_args = shlex.split(codex_args)

    def skill_invocation(self, skill: str) -> str:
        return f"${skill} "

    def command(self, launch: Launch) -> AgentCommand:
        codex = shutil.which(self._codex_command)
        if codex is None:
            raise SessionHostError(
                f"{self._codex_command} is not installed or not on cdeck's PATH."
            )
        # The inline table, as a dotted key is split at every dot of the path.
        trust = f'projects={{{json.dumps(launch.working_dir)}={{trust_level="trusted"}}}}'
        options = [
            "--no-daemon",
            *("-c", trust),
            *("-c", "check_for_update_on_startup=false"),
            *_hook_options(launch.tmux, launch.destination),
            "--dangerously-bypass-hook-trust",
            *self._codex_args,
        ]
        conversation = launch.conversation
        if isinstance(conversation, ResumedConversation):
            argv = [codex, "resume", conversation.id, *options]
        else:
            argv = [codex, *options, conversation.prompt]
        _check_arguments(argv)
        return AgentCommand(argv, {})


def _hook_options(tmux: str, destination: ExchangeDestination) -> list[str]:
    """The `-c` options that have Codex run cdeck's hook program for each event it reports on."""
    # Run by path, without site packages: quick, and sure to be found. Whatever goes wrong, even
    # with the interpreter, Codex sees success and is given no output.
    run = [sys.executable, "-I", "-S", session_hook.__file__, tmux, *map(str, destination)]
    command = json.dumps(f"{shlex.join(run)} >/dev/null 2>&1 || :", ensure_ascii=False)
    options = []
    for event in session_hook.EVENTS:
        timeout = INTERRUPT_TIMEOUT_SECONDS if event == "Interrupt" else HOOK_TIMEOUT_SECONDS
        hook = f'{{type="command",command={command},timeout={timeout}}}'
        options += ["-c", f"hooks.{event}=[{{hooks=[{hook}]}}]"]
    return options


def _check_arguments(argv: list[str]) -> None:
    """Refuse what the operating system could not pass to `codex`."""
    for word in argv:
        if "\0" in word:
            raise SessionHostError("The text for codex holds a NUL character.")
        size = len(word.encode("utf-8", "surrogateescape"))
        if size > MAX_ARGUMENT_BYTES:
            raise SessionHostError(
                f"The text for codex is too long: {size} bytes, "
                f"where at most {MAX_ARGUMENT_BYTES} can be passed."
            )
