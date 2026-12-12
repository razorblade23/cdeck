"""The Codex adapter's launching: the command that runs `codex` in a Session, and whether Codex
can be launched at all.
"""

import json
import shlex
import shutil
import subprocess

from cdeck.agents.launcher import AgentCommand, Launch, ModelChoice, ResumedConversation
from cdeck.session_errors import SessionHostError

# Linux refuses to run a program with a longer argument.
MAX_ARGUMENT_BYTES = 131_071
# How long `codex login status` may take.
LOGIN_CHECK_SECONDS = 5.0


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
    process holds its own environment.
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
            *self._codex_args,
        ]
        conversation = launch.conversation
        if isinstance(conversation, ResumedConversation):
            argv = [codex, "resume", conversation.id, *options]
        else:
            argv = [codex, *options, conversation.prompt]
        _check_arguments(argv)
        return AgentCommand(argv, {})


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
