"""The Codex adapter's launching: the command that runs `codex` in a Session, and whether Codex
can be launched at all.
"""

import json
import shlex
import shutil
import subprocess
import sys
import threading
import time

from cdeck.agents.codex import model_listing, session_hook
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
# How long Codex's list of models is kept. It depends on the plan and the Codex version.
MODELS_CACHE_SECONDS = 300.0
# How long a failed listing is not tried again, so that a Codex logged out is not run for every
# request, and a login is noticed soon.
MODELS_FAILURE_SECONDS = 30.0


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

    def __init__(self, *, codex_args: str = "", codex_command: str = "codex") -> None:
        self._codex_command = codex_command
        self._codex_args = shlex.split(codex_args)
        self._models_lock = threading.Lock()
        self._models: tuple[ModelChoice, ...] = ()
        self._models_valid_until = 0.0  # on the monotonic clock; in memory only, never stored

    @property
    def models(self) -> tuple[ModelChoice, ...]:
        """The visible models Codex lists (`model/list`), kept a few minutes. Empty if Codex is
        missing, logged out, too slow or fails: this never raises.
        """
        with self._models_lock:
            if time.monotonic() >= self._models_valid_until:
                try:
                    self._models = model_listing.list_models(self._codex_command)
                    keep = MODELS_CACHE_SECONDS
                except Exception:  # noqa: BLE001 - whatever goes wrong, the list is empty
                    self._models = ()
                    keep = MODELS_FAILURE_SECONDS
                self._models_valid_until = time.monotonic() + keep
            return self._models

    def skill_invocation(self, skill: str) -> str:
        return f"${skill} "

    def shows_stashed_draft(self, screen: str) -> bool:
        return False  # cdeck stashes nothing in Codex

    def command(self, launch: Launch) -> AgentCommand:
        codex = shutil.which(self._codex_command)
        if codex is None:
            raise SessionHostError(
                f"{self._codex_command} is not installed or not on cdeck's PATH."
            )
        # The inline table, as a dotted key is split at every dot of the path.
        trust = f'projects={{{json.dumps(launch.working_dir)}={{trust_level="trusted"}}}}'
        codex_args = self._codex_args
        model_args: list[str] = []
        if launch.model is not None:
            codex_args = _without_model(codex_args)
            # Before the user's, which may hold a `--` that would make it no option.
            model_args = ["-m", launch.model]
        options = [
            "--no-daemon",
            *("-c", trust),
            *("-c", "check_for_update_on_startup=false"),
            *_hook_options(launch.tmux, launch.destination),
            "--dangerously-bypass-hook-trust",
            *model_args,
            *codex_args,
        ]
        conversation = launch.conversation
        if isinstance(conversation, ResumedConversation):
            argv = [codex, "resume", conversation.id, *options]
        else:
            argv = [codex, *options]
            if conversation.prompt is not None:
                argv.append(conversation.prompt)
        _check_arguments(argv)
        return AgentCommand(argv, {})


def _without_model(codex_args: list[str]) -> list[str]:
    """The arguments without the options that choose a model: `-m` and `--model` (each with its
    value, or as `--model=x` or `-mx`) and `-c model=...`, which a launch's model replaces.
    """
    others = []
    words = iter(codex_args)
    for word in words:
        if word == "--":  # no options after this
            others += [word, *words]
        elif word in ("-m", "--model", "-c", "--config"):
            value = next(words, None)
            if value is None:
                others.append(word)  # for `codex` to refuse
            elif word in ("-c", "--config") and not _sets_model(value):
                others += [word, value]
        elif _inline_value(word):
            continue
        else:
            others.append(word)
    return others


def _inline_value(word: str) -> bool:
    """Whether the word holds a model option in one: `--model=x`, `-mx`, `-cmodel=x`, ..."""
    if word.startswith("--config="):
        return _sets_model(word.removeprefix("--config="))
    if word.startswith("--"):
        return word.startswith("--model=")
    if word.startswith("-c"):
        return _sets_model(word[2:])
    return word.startswith("-m")


def _sets_model(config: str) -> bool:
    """Whether the `-c` value sets the key `model` (and not, say, `model_provider`)."""
    return config.partition("=")[0].strip() == "model"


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
