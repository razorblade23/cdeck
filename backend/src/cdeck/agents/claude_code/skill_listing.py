"""The Claude Code adapter's skill listing: the call to a `claude` of its own that lists the
skills Claude Code offers in a directory.

It speaks the control protocol of the Agent SDK, which is not a documented interface of the
command line: one `initialize` request, answered with the commands there are. No prompt is sent,
so no model is asked.
"""

import json
import os
import subprocess
from threading import Event

from cdeck.agents.calls import run_call
from cdeck.agents.claude_code.program import find_claude
from cdeck.agents.skill_lister import Skill
from cdeck.data_dir import data_directory
from cdeck.session_errors import SessionHostError
from cdeck.working_dirs import check_working_dir

TIMEOUT_SECONDS = 20.0
MAX_ERROR_CHARACTERS = 500  # of what a failed listing printed, for the user
# The options of the `claude` that lists the skills. It saves no conversation, starts none of the
# configured MCP servers and runs no hooks, though those an administrator manages cannot be
# turned off.
OPTIONS = (
    *("-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"),
    "--no-session-persistence",
    "--strict-mcp-config",
    *("--settings", json.dumps({"disableAllHooks": True})),
)
REQUEST_ID = "1"
REQUEST = {
    "type": "control_request",
    "request_id": REQUEST_ID,
    "request": {"subtype": "initialize"},
}


class ClaudeCodeSkillLister:
    """Lists skills by a `claude` of its own, which gets none of the extra arguments for Sessions
    and is ended after `timeout_seconds`. The global ones are listed in `global_listing_dir`,
    which is made if need be; by default one in the user's data directory.
    """

    def __init__(
        self,
        *,
        claude_command: str = "claude",
        global_listing_dir: str | os.PathLike[str] | None = None,
        timeout_seconds: float = TIMEOUT_SECONDS,
    ) -> None:
        self._claude_command = claude_command
        # Nothing is ever put in it, so that no Project's skills are listed there.
        self._global_listing_dir = os.path.abspath(
            global_listing_dir or os.path.join(data_directory(), "global-skills")
        )
        self._timeout_seconds = timeout_seconds

    def list_skills(self, working_dir: str | None, stop: Event | None = None) -> list[Skill]:
        if working_dir is None:
            working_dir = self._global_listing_dir
            try:
                os.makedirs(working_dir, mode=0o700, exist_ok=True)
            except OSError as error:
                raise SessionHostError(
                    f"Could not make the directory {working_dir}: {error}"
                ) from error
        else:
            check_working_dir(working_dir)
        return list_skills(
            find_claude(self._claude_command),
            working_dir,
            timeout_seconds=self._timeout_seconds,
            stop=stop or Event(),
        )


def list_skills(claude: str, directory: str, *, timeout_seconds: float, stop: Event) -> list[Skill]:
    """The skills that the `claude` at this path lists when run in the directory, without those it
    marks as built-in, in its order and each name once.

    Raises SessionHostError if it can't be run or lists nothing that can be read, or if `stop` is
    set meanwhile, which ends whatever it runs.
    """
    try:
        result = run_call(
            [claude, *OPTIONS],
            json.dumps(REQUEST) + "\n",
            directory,
            timeout_seconds,
            stop,
            agent="Claude Code",
        )
    except OSError as error:
        raise SessionHostError(f"Could not run Claude Code: {error}") from error
    response = _response(result.stdout)
    if response is None:
        raise _failure(result)
    if response.get("subtype") != "success":
        why = _text(str(response.get("error", "it gave no reason")))[:MAX_ERROR_CHARACTERS]
        raise SessionHostError(f"Claude Code could not list its skills: {why}")
    try:
        return _skills(response["response"]["commands"])
    except (KeyError, TypeError, AttributeError) as error:
        raise SessionHostError(
            "Claude Code listed its skills in a form cdeck does not understand."
        ) from error


def _response(output: str) -> dict | None:
    """The answer to the request among the lines Claude Code printed; None if it is not there."""
    # Split at newlines alone: JSON may hold the other characters that end a line.
    for line in output.split("\n"):
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("type") == "control_response":
            response = message.get("response")
            if isinstance(response, dict) and response.get("request_id") == REQUEST_ID:
                return response
    return None


def _skills(commands: list[dict]) -> list[Skill]:
    if not isinstance(commands, list):
        raise TypeError("The commands are not a list.")
    skills: dict[str, Skill] = {}
    for command in commands:
        if command.get("builtin") is True:
            continue
        name = command["name"]
        if not isinstance(name, str) or not name:
            raise TypeError("A command has no name.")
        name = _text(name)
        description = command.get("description")
        description = _text(description) if isinstance(description, str) else ""
        skills.setdefault(name, Skill(name, description))
    return list(skills.values())


def _failure(result: subprocess.CompletedProcess[str]) -> SessionHostError:
    why = " ".join(f"{result.stderr} {result.stdout}".split())[:MAX_ERROR_CHARACTERS]
    how = "did not list its skills"
    if result.returncode != 0:
        how = f"exited with status {result.returncode}"
    return SessionHostError(f"Claude Code {how}: {why or 'it printed nothing'}")


def _text(text: str) -> str:
    """The text with whatever no encoding takes, a lone surrogate, replaced."""
    return text.encode("utf-8", "replace").decode("utf-8")
