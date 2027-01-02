"""The Codex adapter's Agent step (ADR-0030, ADR-0019): the builder, parser and judge that the
supervisor loads by path, and the small class cdeck uses to find them.

Only the standard library may be imported here, as the supervisor loads this file on its own.

The builder turns a request, which holds intent, into `codex exec --json` under a permission
profile of its own, passed as `-c` overrides. It turns no Grant into a boundary: the whole process
runs in cdeck's Sandbox (ADR-0057), which the supervisor puts before the command with what `needs`
declares, and Codex's own sandbox stays on inside it, with one fixed profile, only to keep the
login from the step's commands. The profile is never replaced by `-s`, which would discard it.
Codex makes its own conversation id, which the stream gives with `thread.started`:
the parser reports it as a `conversation` event, and the judge as the fact `conversation_id`.
A step that dies before it has none, and so nothing to Resume.
"""

import glob
import json
import os
import re
import shutil
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

FORMAT = 1
GENTLE_SECONDS = 30.0  # SIGINT is Codex's interrupt, after which it exits
TERM_SECONDS = 10.0
POLL_SECONDS = 0.5  # how often the supervisor asks `poll` how many tokens the step has used
TAIL_BYTES = 64 * 1024  # how much of the end of the conversation file is read for its last total
SUMMARY_LENGTH = 160
PROFILE = "cdeck"
LAST_MESSAGE = "last-message.txt"
OUTPUT_SCHEMA = "output-schema.json"
# The step may name MCP servers (ADR-0058): the supervisor wraps each in the Sandbox first.
TAKES_MCP_SERVERS = True
# How long Codex waits for a server to start, as long as Claude Code's MCP_TIMEOUT.
MCP_STARTUP_SECONDS = 120
# Codex starts a server with a trimmed environment: these are kept, so the server's own `srt` finds
# the proxy of the step's Sandbox.
MCP_ENV_VARS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "ALL_PROXY",
    "all_proxy",
    "NO_PROXY",
    "no_proxy",
)
# What Codex prints, before the turn, when a server it was told is `required` fails to start.
# What follows is `<name>: <reason>` for each, joined by `; `.
MCP_FAILED = re.compile(r"required MCP servers failed to initialize: (?P<failures>.+)")
# Where Codex keeps its login and your conversations, which no Grant may read but for what inside
# it holds skills and plugins, as with Claude Code's own.
READABLE_IN_CODEX_HOME = ("skills", "plugins/cache")
CODEX_HOME = "~/.codex"
# What Codex needs to reach: its API, and where it renews its login.
API_DOMAINS = ("chatgpt.com", "api.openai.com", "auth.openai.com")
# Copied in each adapter and the Sandbox: ADR-0019 has them load by path, so none imports another.
FALLBACK_PATH = ("~/.local/bin", "/usr/local/bin", "/usr/bin", "/bin")
# What an error says when the sandbox, or the proxy that lets it reach some domains, could not
# start: `bwrap` (its program), the sandbox named as what failed or is unavailable, a failure to
# start it, or a proxy that can't start. A proxy that can't start fails the step: it never runs
# with the network open instead. A sandbox mentioned in passing, as of a command that failed in
# it, is not a sandbox that could not start.
_FAILED = r"(fail(ed|ure)?|error|unavailable|not available|could not|couldn't|cannot|can't|unable)"
SANDBOX_MESSAGE = re.compile(
    r"\bbwrap\b|\bbubblewrap\b"
    r"|sandbox dependencies (are )?(not available|missing)"
    rf"|\bsandbox( (setup|initiali[sz]ation|startup|creation))?( is)? {_FAILED}"
    r"|(fail(ed)?|unable|could not|couldn't|cannot|can't) (to )?"
    r"(start|create|set up|initiali[sz]e|enter|spawn|launch|get) (the |a |its )?(\w+ )?"
    r"(sandbox|bridge)"
    r"|network[ _-]?proxy|proxy.{0,40}(start|bind)|failed to get [\w ]{0,20}proxy",
    re.I,
)
DENIED_PATCH = re.compile(r"patch rejected:[^\"\\\n]*", re.IGNORECASE)


# What an error Codex prints says when the Plan limit is reached, in Codex's own words.
USAGE_LIMIT_MESSAGE = re.compile(r"usage limit", re.IGNORECASE)
# What an error says when the login did not work. Codex gives no more than its words.
LOGIN_FAILED_MESSAGE = re.compile(
    r"(access token|authentication session) could not be refreshed"
    r"|unauthorized \(401\)|unexpected status 401 Unauthorized",
    re.IGNORECASE,
)
# Never logged in, which only standard error says, before any event.
NOT_LOGGED_IN_MESSAGE = re.compile(r"Not logged in\. Run `codex login`")


class AdapterError(Exception):
    """The step can't be set up, for a reason worth showing."""


class CodexStepAdapter:
    """What cdeck asks of the adapter for an Agent step outside the supervisor's run of it."""

    display_name = "Codex"

    @property
    def credential_paths(self) -> dict[str, tuple[str, ...]]:
        """The places no Grant may read, each with what inside it may be: `~/.codex`, and
        `$CODEX_HOME` where it is set elsewhere.
        """
        places = [CODEX_HOME]
        moved = os.environ.get("CODEX_HOME", "")
        if os.path.isabs(moved) and os.path.normpath(moved) != os.path.expanduser(CODEX_HOME):
            places.append(moved)
        return {place: READABLE_IN_CODEX_HOME for place in places}

    # Codex makes its own id and can't be given one: it comes in the stream, after launch.
    gives_conversation_id = False
    # Its models are Codex's own (ADR-0033): a step is given one by the Dispatch choice if Codex
    # lists it, else by the step's `model:`, else by Codex's Default model.
    offers_models = True
    # Codex treats an unknown `$name` as text, so the skill is checked against its list first.
    checks_skill_before_launch = True

    @property
    def module_path(self) -> str:
        """The file of the builder, parser and judge, which the supervisor loads."""
        return __file__

    def new_conversation_id(self) -> str:
        """Not Codex's own id, which is learnt from the stream, but one for the Attempt's record."""
        return str(uuid4())

    def skill_invocation(self, skill: str) -> str:
        return f"${skill} "


# --- the builder ---------------------------------------------------------------------------


def build(request: dict[str, Any], attempt_directory: str, temporary: str) -> dict[str, Any]:
    """What to run for the request: the command, its environment and directory, and what to
    clean up after it. `temporary` is the step's private directory, which the supervisor made and
    removes: Codex's only writable temporary space, as its `:tmpdir` is whatever TMPDIR names.
    """
    codex = shutil.which("codex")
    if codex is None:
        raise AdapterError("codex is not installed or not on cdeck's PATH.")
    directory = os.path.abspath(request["directory"])
    changes_files = bool(request.get("changes_files"))
    grants = request.get("grants") or {}

    common, git_directory = _git_directories(directory)
    task_files = request.get("task_files")
    tasks_folder = request.get("tasks_folder")
    filesystem = _filesystem(
        directory, changes_files, common, git_directory, task_files, tasks_folder
    )

    last_message = os.path.join(attempt_directory, LAST_MESSAGE)
    # Made here, as the Sandbox can make Codex write this file alone, and only one that exists.
    open(os.open(last_message, os.O_WRONLY | os.O_CREAT, 0o600), "w").close()
    argv = [
        codex,
        "exec",
        "--json",
        "--ignore-user-config",  # none of the user's plugins, MCP servers or settings
        "--ignore-rules",
        "--skip-git-repo-check",
        "--disable",
        "hooks",
        "-c",
        'approval_policy="never"',
        *_profile(filesystem),
        "-c",
        f'default_permissions="{PROFILE}"',
        "-c",
        f'web_search="{"live" if grants.get("web_tools") else "disabled"}"',
        "-o",
        last_message,
    ]
    for server in _servers(request):
        argv += ["-c", f"mcp_servers.{server['name']}={_server_table(server)}"]
    if request.get("output_schema"):
        schema = os.path.join(attempt_directory, OUTPUT_SCHEMA)
        with open(os.open(schema, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            json.dump(request["output_schema"], file)
        argv += ["--output-schema", schema]
    if request.get("model"):
        argv += ["-m", request["model"]]
    if request.get("thinking"):
        argv += ["-c", f'model_reasoning_effort="{request["thinking"]}"']
    argv.append("-")  # the prompt is read from stdin, not an argument that others could read

    return {
        "argv": argv,
        "cwd": directory,
        "env": _environment(temporary, codex, grants),
        "stdin": request["prompt"],
        "close_stdin_on": None,  # closed once the prompt is in
        "gentle_signal": "SIGINT",  # Codex interrupts its turn, and exits
        "gentle_seconds": GENTLE_SECONDS,
        "term_seconds": TERM_SECONDS,
        "poll_seconds": POLL_SECONDS,
        "cleanup_empty_files": _git_locks(common),
    }


def needs(request: dict[str, Any], attempt_directory: str, temporary: str) -> dict[str, Any] | None:
    """What the Codex process needs, which no Grant can name, for cdeck's Sandbox to add to it
    alone (ADR-0057): its package and the directory its launcher is found in (a script, which
    needs Node beside it), Node, which the Sandbox looks up, the login and state it writes, its
    API and its private temporary directory, which the Sandbox would otherwise point at its own.
    Its own sandbox makes no socket, but a step with MCP servers has their nested `srt` make bridge
    sockets. Never None, as Codex has no Model step.
    """
    codex = shutil.which("codex")
    if codex is None:
        raise AdapterError("codex is not installed or not on cdeck's PATH.")
    package = Path(codex).resolve().parent.parent
    read = [str(package), os.path.dirname(codex)]
    # Where npm puts the `vendor` directory outside the package, which the sandbox of Codex runs.
    read += [v for v in _vendor_directories(codex) if not _inside(str(package), v)]
    if request.get("output_schema"):  # the file the builder wrote, which it reads
        read.append(os.path.join(attempt_directory, OUTPUT_SCHEMA))
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    return {
        "read": list(dict.fromkeys(read)),
        # And the one file of the Attempt it writes its last message to, which the supervisor reads.
        "write": [home, os.path.join(attempt_directory, LAST_MESSAGE)],
        "domains": list(API_DOMAINS),
        "unix_sockets": bool(request.get("mcp_servers")),
        "node": True,  # its launcher is a script
        "env": {"TMPDIR": temporary},
    }


def _servers(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The MCP servers the step names, each with its command wrapped by the supervisor."""
    servers = request.get("mcp_servers") or []
    if any("wrapped" not in server for server in servers):
        raise AdapterError("An MCP server was not wrapped by the Sandbox.")
    return servers


def _server_table(server: dict[str, Any]) -> str:
    """One server as an inline TOML table for `-c mcp_servers.<name>=`: the wrapped argv and the
    `env` of its `srt` (the server's own `env` is set inside its Sandbox, by the argv), started
    `required` so a server that fails ends the step before the turn. With `tools:`, only those are
    offered, each approved, as `approval_policy="never"` refuses any other that is not read-only.
    Tool names go inside the table, quoted, as they may hold dots.
    """
    wrapped = server["wrapped"]
    command, *args = wrapped["argv"]
    entries = {
        "command": _string(command),
        "args": _array(args),
        "env": _table(wrapped["env"]),
        "env_vars": _array(MCP_ENV_VARS),
        "required": "true",
        "startup_timeout_sec": str(MCP_STARTUP_SECONDS),
    }
    tools = server.get("tools") or []
    if tools:
        entries["enabled_tools"] = _array(tools)
        entries["tools"] = (
            "{" + ", ".join(f'{_string(tool)}={{approval_mode="approve"}}' for tool in tools) + "}"
        )
    return "{" + ", ".join(f"{k}={v}" for k, v in entries.items()) + "}"


def _git_locks(common: str) -> list[str]:
    if not common:
        return []
    return [os.path.join(common, name) for name in ("config.lock", "config.worktree.lock")]


def _profile(filesystem: dict[str, str]) -> list[str]:
    """The permission profile as `-c` overrides: what may be read and written, and the network,
    which is on with no proxy and no domain of Codex's own. The commands then inherit the proxy of
    cdeck's Sandbox, whose allowlist alone decides what they reach. (With Codex's own proxy and a
    domain of `*`, a private address was refused and a public one got no answer.)
    """
    return [
        "-c",
        f"permissions.{PROFILE}.filesystem={_table(filesystem)}",
        "-c",
        f"permissions.{PROFILE}.network.enabled=true",
    ]


def _table(entries: dict[str, str]) -> str:
    """An inline TOML table of strings. A JSON string is a TOML basic string."""
    return "{" + ", ".join(f"{_string(k)}={_string(v)}" for k, v in entries.items()) + "}"


def _array(items: Any) -> str:
    """An inline TOML array of strings."""
    return "[" + ", ".join(_string(item) for item in items) + "]"


def _string(text: str) -> str:
    """A TOML basic string: a JSON string with characters beyond ASCII left as they are, as TOML
    has no surrogate pairs, and DEL escaped, which JSON leaves bare and TOML refuses.
    """
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _filesystem(
    directory: str,
    changes_files: bool,
    common: str,
    git_directory: str,
    task_files: str | None = None,
    tasks_folder: str | None = None,
) -> dict[str, str]:
    """The profile, fixed: it names no Grant. Everything may be read that the Sandbox lets the
    process see, less Codex's own files, which are named so that its commands can't open the login.
    What the step may write is its directory and its temporary directory.
    """
    home = os.path.expanduser("~")
    profile = {"/": "read", ":tmpdir": "write"}
    # Only those that exist, as bwrap fails on a denied path that doesn't.
    secrets = [
        os.path.join(home, ".codex"),
        os.environ.get("CODEX_HOME"),
        os.environ.get("XDG_RUNTIME_DIR"),
    ]
    for path in secrets:
        if path and os.path.isdir(path):
            profile[os.path.abspath(path)] = "deny"
    access = "write" if changes_files else "read"
    profile[directory] = access
    # Git's own directory under a writable root is protected, so a step that commits is given it.
    for git in (common, git_directory):
        if git:
            profile[git] = access
    if task_files:  # the Task's own uploaded files, which no step may write
        profile[task_files] = "read"
    if tasks_folder:  # the Project's other Tasks, in the temporary directory it may else write
        profile[tasks_folder] = "read"
    if changes_files:
        # Read but never written, even where they don't exist yet. Not `deny`, which also hides
        # them from the step and makes bwrap fail where they are missing.
        for name in (".codex", ".agents"):
            profile[os.path.join(directory, name)] = "read"
    return profile


def _inside(directory: str, path: str) -> bool:
    return os.path.commonpath([directory, path]) == directory


def _vendor_directories(codex: str) -> list[str]:
    """The directories of the Codex program itself, which the sandbox must be able to read: the
    `vendor` directory of its package, which npm puts inside it or beside it, or the directory of
    a program that is not a script.
    """
    real = Path(codex).resolve()
    package = real.parent.parent
    patterns = (
        str(package / "node_modules" / "@openai" / "codex-*" / "vendor"),
        str(package.parent / "codex-*" / "vendor"),
        str(package / "vendor"),
    )
    found = [path for pattern in patterns for path in sorted(glob.glob(pattern))]
    return found or [str(real.parent)]


def _cache_variables(cache: str, caches: dict[str, str]) -> dict[str, str]:
    """The variables that point into the step's private cache: `XDG_CACHE_HOME`, npm's, and those
    of its Grants' `caches`. Copied from the Sandbox, as `FALLBACK_PATH` is.
    """
    return {
        "XDG_CACHE_HOME": cache,
        # npm keeps its cache in `~/.npm` and does not follow XDG.
        "npm_config_cache": os.path.join(cache, "npm"),
        **{name: os.path.join(cache, path) for name, path in caches.items()},
    }


def _environment(temporary: str, codex: str, grants: dict[str, Any]) -> dict[str, str]:
    """All the Agent inherits: no `TMUX`, no API keys, no tokens, nothing that was in cdeck's own
    environment but what Codex needs to find its login and its own interpreter.
    """
    home = os.path.expanduser("~")
    path = [os.path.dirname(codex), *(os.path.expanduser(entry) for entry in FALLBACK_PATH)]
    for granted in grants.get("read") or []:
        granted = os.path.expanduser(granted)
        path += [granted, os.path.join(granted, "bin")]
    environment = {
        "HOME": home,
        "USER": os.environ.get("USER", ""),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PATH": os.pathsep.join(path),
        "TMPDIR": temporary,
        # The supervisor creates these directories.
        **_cache_variables(os.path.join(temporary, "cache"), grants.get("caches") or {}),
        "CODEX_HOME": os.environ.get("CODEX_HOME", ""),
    }
    return {name: value for name, value in environment.items() if value}


def _git_directories(directory: str) -> tuple[str, str]:
    """The `.git` directory shared by the working directory's Worktrees and, for a Worktree, its
    own directory inside it; ('', '') without git, and the second '' for a plain repository.
    """
    try:
        dot_git = Path(directory) / ".git"
        if dot_git.is_dir():
            return str(dot_git), ""
        pointer = dot_git.read_text(encoding="utf-8").strip()
        git_dir = Path(directory, pointer.removeprefix("gitdir:").strip()).resolve()
        common = git_dir / "commondir"
        if common.is_file():
            return str((git_dir / common.read_text(encoding="utf-8").strip()).resolve()), str(
                git_dir
            )
        return str(git_dir), ""
    except (OSError, ValueError):
        return "", ""


# --- the parser ----------------------------------------------------------------------------


def parse(line: str, request: dict[str, Any]) -> list[dict[str, Any]]:
    """cdeck's own events for one line of `codex exec --json`. A line that isn't an event, or is
    of a kind not known, gives none.
    """
    event = _json(line)
    if event is None:
        return []
    kind = event.get("type")
    if kind == "thread.started" and event.get("thread_id"):
        request["_thread_id"] = str(event["thread_id"])
        return [
            {"kind": "note", "text": "Codex started."},
            {"kind": "conversation", "id": str(event["thread_id"])},
        ]
    if kind == "item.completed" and isinstance(event.get("item"), dict):
        return _item_events(event["item"])
    if kind == "turn.completed":
        events = _denial_events(str(request.get("_thread_id") or ""))
        events.append({"kind": "usage", "cost_usd": None, "turns": None, "tokens": _tokens(event)})
        events.append({"kind": "turn_result"})
        return events
    if kind in ("turn.failed", "error"):
        return [{"kind": "note", "text": _error_message(event) or "Codex reported an error."}]
    return []


def _item_events(item: dict[str, Any]) -> list[dict[str, Any]]:
    kind = item.get("type")
    if kind == "agent_message" and item.get("text"):
        return [{"kind": "text", "text": str(item["text"])}]
    if kind == "command_execution":
        failed = item.get("status") == "failed" or item.get("exit_code") not in (0, None)
        return [
            {
                "kind": "tool_use",
                "id": item.get("id"),
                "name": "Bash",
                "summary": _summary("Bash", str(item.get("command", ""))),
            },
            {"kind": "tool_result", "id": item.get("id"), "status": "error" if failed else "ok"},
        ]
    if kind == "file_change":
        changes = [c for c in item.get("changes") or [] if isinstance(c, dict)]
        paths = ", ".join(str(c.get("path", "")) for c in changes)
        return [
            {
                "kind": "tool_use",
                "id": item.get("id"),
                "name": "Patch",
                "summary": _summary("Patch", paths),
            },
            {
                "kind": "tool_result",
                "id": item.get("id"),
                "status": "error" if item.get("status") == "failed" else "ok",
            },
        ]
    if kind == "error" and item.get("message"):
        return [{"kind": "note", "text": str(item["message"])}]
    return []


def _json(line: str) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _summary(name: str, detail: str) -> str:
    """One line on what a tool was asked to do."""
    text = " ".join(f"{name} {detail}".split())
    return text if len(text) <= SUMMARY_LENGTH else text[: SUMMARY_LENGTH - 1] + "…"


def _tokens(turn: dict[str, Any]) -> dict[str, int] | None:
    """The tokens of a turn. Codex's `input_tokens` includes the cached ones."""
    usage = turn.get("usage")
    if not isinstance(usage, dict):
        return None
    return {
        name: int(usage[key])
        for name, key in (
            ("input", "input_tokens"),
            ("output", "output_tokens"),
            ("cache_read", "cached_input_tokens"),
            ("reasoning", "reasoning_output_tokens"),
        )
        if isinstance(usage.get(key), int | float)
    }


def _error_message(event: dict[str, Any]) -> str | None:
    error = event.get("error")
    message = error.get("message") if isinstance(error, dict) else event.get("message")
    return _tail(message) if isinstance(message, str) and message else None


def _conversation_file(thread_id: str) -> str | None:
    """Where Codex keeps the conversation, which holds what its stream leaves out."""
    if not thread_id or not re.fullmatch(r"[0-9A-Za-z-]+", thread_id):
        return None
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    pattern = os.path.join(glob.escape(home), "sessions", "**", f"rollout-*-{thread_id}.jsonl")
    found = sorted(glob.glob(pattern, recursive=True))
    return found[-1] if found else None


def _denials(thread_id: str) -> list[dict[str, Any]]:
    """The patches the sandbox refused, which Codex's stream doesn't show but its conversation
    file does, in the output it gave back to the model.
    """
    path = _conversation_file(thread_id)
    if path is None:
        return []
    denials: list[dict[str, Any]] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            for line in file:
                record = _json(line)
                payload = record.get("payload") if record else None
                if not isinstance(payload, dict) or not str(payload.get("type", "")).endswith(
                    "_call_output"
                ):
                    continue
                output = payload.get("output")
                text = output if isinstance(output, str) else json.dumps(output)
                for match in DENIED_PATCH.finditer(text):
                    denials.append({"tool": "apply_patch", "summary": _summary("", match.group(0))})
    except OSError:
        return []
    return denials


def _denial_events(thread_id: str) -> list[dict[str, Any]]:
    return [{"kind": "permission_denial", **denial} for denial in _denials(thread_id)]


def token_totals(path: str) -> dict[str, int] | None:
    """The tokens a conversation has used so far, from the last `token_count` its file records:
    Codex's running totals over every model call, as `total`, `input` (which includes the
    `cache_read` ones), `output` and `reasoning`. None where the file has none yet or can't be
    read. Only the end of the file is read, since the last total is the one that counts.
    """
    return _from_tail(path, _totals_of)


def conversation_plan_limits(thread_id: str) -> dict[str, Any] | None:
    """The Plan limit readings the conversation's last `token_count` carries, as an Attempt keeps
    them: `{five_hour, seven_day}`, each `{utilization, resets_at}` (a fraction, and UTC text).
    The primary window is the 5-hour one and the secondary the weekly one. None where the file
    has no reading.
    """
    path = _conversation_file(thread_id)
    return _from_tail(path, _limits_of) if path else None


def _from_tail(path: str, read: Callable[[bytes], Any]) -> Any:
    """What `read` makes of the last line of the file that holds a `token_count` and gives
    something, looking from the end of the file backwards; None if none does or it can't be read.
    """
    try:
        with open(path, "rb") as file:
            size = file.seek(0, os.SEEK_END)
            length = TAIL_BYTES
            while True:
                start = max(0, size - length)
                file.seek(start)
                data = file.read(size - start)
                # The first line of a piece cut from the middle may be half a line.
                lines = data.split(b"\n")[1:] if start > 0 else data.split(b"\n")
                for line in reversed(lines):
                    if b"token_count" in line and (found := read(line)) is not None:
                        return found
                if start == 0:
                    return None
                length *= 4
    except OSError:
        return None


def _limits_of(line: bytes) -> dict[str, Any] | None:
    record = _json(line.decode("utf-8", errors="replace"))
    payload = record.get("payload") if record else None
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    given = payload.get("rate_limits")
    found: dict[str, Any] = {}
    for key, name in (("primary", "five_hour"), ("secondary", "seven_day")):
        window = given.get(key) if isinstance(given, dict) else None
        used = window.get("used_percent") if isinstance(window, dict) else None
        resets = _time(window.get("resets_at")) if isinstance(window, dict) else None
        if isinstance(used, int | float) and not isinstance(used, bool) and resets:
            found[name] = {"utilization": used / 100, "resets_at": resets}
    return found or None


def _time(value: Any) -> str | None:
    """A reset time given in epoch seconds, as UTC text."""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value, UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _totals_of(line: bytes) -> dict[str, int] | None:
    record = _json(line.decode("utf-8", errors="replace"))
    payload = record.get("payload") if record else None
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    info = payload.get("info")
    usage = info.get("total_token_usage") if isinstance(info, dict) else None
    if not isinstance(usage, dict):
        return None
    numbers = {
        name: int(usage[key])
        for name, key in (
            ("input", "input_tokens"),
            ("output", "output_tokens"),
            ("cache_read", "cached_input_tokens"),
            ("reasoning", "reasoning_output_tokens"),
            ("total", "total_tokens"),
        )
        if isinstance(usage.get(key), int | float)
    }
    if "total" not in numbers:
        if "input" not in numbers and "output" not in numbers:
            return None
        numbers["total"] = numbers.get("input", 0) + numbers.get("output", 0)
    return numbers


def conversation_token_totals(thread_id: str) -> dict[str, int] | None:
    """`token_totals` of the conversation Codex made under this id, or None."""
    path = _conversation_file(thread_id)
    return token_totals(path) if path else None


def poll(request: dict[str, Any]) -> list[dict[str, Any]]:
    """What the supervisor asks every `poll_seconds` while the step runs: the tokens used so far,
    as a `tokens_used` event when they have changed, and, once they pass `limits.tokens`, an event
    that ends the step. Codex's stream gives no total until a turn ends, but its conversation
    file records one after each model call, so the step overshoots by at most one.
    """
    thread_id = request.get("_thread_id")
    if not thread_id:
        return []
    path = request.get("_conversation_file") or _conversation_file(str(thread_id))
    if not path:
        return []
    request["_conversation_file"] = path  # found once, not searched for again
    totals = token_totals(path)
    if totals is None:
        return []
    events: list[dict[str, Any]] = []
    if totals["total"] != request.get("_tokens_used"):
        request["_tokens_used"] = totals["total"]
        events.append({"kind": "tokens_used", "used": totals["total"]})
    limit = (request.get("limits") or {}).get("tokens")
    if isinstance(limit, int) and totals["total"] > limit:
        events.append(
            {
                "kind": "note",
                "text": f"The step used {totals['total']:,} tokens, past its limit of {limit:,}.",
                "stop": True,
                "ended_by": "token_limit",
            }
        )
    return events


# --- the judge -----------------------------------------------------------------------------


def judge(
    lines: list[str],
    exit_code: int | None,
    ended_by: str | None,
    stderr: str,
    request: dict[str, Any],
) -> dict[str, Any]:
    """How the Attempt ended, from what the Agent printed and how it exited. Codex exits with 1
    for every failure, so the exit code decides nothing: a step succeeded when its turn completed,
    with the structured output asked for.
    """
    events = [e for e in (_json(line) for line in lines) if e is not None]
    thread_id = next((e["thread_id"] for e in events if e.get("type") == "thread.started"), None)
    completed = [e for e in events if e.get("type") == "turn.completed"]
    messages = [
        i["text"]
        for e in events
        if e.get("type") == "item.completed"
        for i in [e.get("item")]
        if isinstance(i, dict)
        and i.get("type") == "agent_message"
        and isinstance(i.get("text"), str)
    ]
    structured = _structured(messages[-1]) if messages else None
    totals = conversation_token_totals(str(thread_id or ""))
    facts = {
        "conversation_id": thread_id,
        "structured_output": structured,
        "final_text": messages[-1] if messages else None,
        "turns": None,  # Codex reports none, nor a cost, which stays unknown and never $0
        "duration_ms": None,
        "cost_usd": None,
        "tokens": _sum_tokens(completed),
        "tokens_used": (totals or {}).get("total"),
        "permission_denials": _denials(str(thread_id or "")),
        "plan_limits_start": None,
        "plan_limits": conversation_plan_limits(str(thread_id or "")),
    }

    def outcome(kind: str, reason: str | None = None, **more: Any) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "result": kind,
            "reason": reason,
            "reset": more.pop("reset", None),
            "message": more.pop("message", None),
            "facts": facts,
        }

    if ended_by == "cancelled":
        return outcome("cancelled")
    if ended_by == "time_limit":
        return outcome("failed", "time_limit")
    if ended_by == "token_limit":
        used, limit = facts["tokens_used"], (request.get("limits") or {}).get("tokens")
        detail = f"{used:,} tokens used" if used is not None else "tokens used past it"
        return outcome("failed", "token_limit", message=f"{detail}, limit {limit:,}.")
    last = next((e for e in reversed(events) if _ends_turn(e)), None)
    if last is None or last.get("type") != "turn.completed":
        failed = MCP_FAILED.search(stderr)
        if failed:
            message = _mcp_message(failed["failures"], request)
            return outcome("failed", "mcp_unavailable", message=message)
        problem = _error_text(events) or _tail(stderr)
        stopped, reset = _plan_limit_stop(str(thread_id or ""), _error_text(events))
        if stopped:
            return outcome("stopped_by_plan_limit", reset=reset)
        if SANDBOX_MESSAGE.search(problem or ""):
            return outcome("failed", "sandbox_unavailable", message=problem)
        if last is None and (exit_code is None or exit_code < 0 or exit_code in (130, 137, 143)):
            return outcome("failed", "interrupted")
        if _login_failed(events, stderr):
            return outcome("failed", "login_failed", message=problem)
        return outcome("failed", "error_result", message=problem)
    if request.get("output_schema") and not isinstance(structured, dict):
        return outcome("failed", "no_structured_output")
    return outcome("succeeded")


def _mcp_message(failures: str, request: dict[str, Any]) -> str:
    """The message for Codex's list of `<name>: <reason>`, joined by `; ` when several failed.
    Only the step's own servers are named, so a reason that holds `; word: ` names no other.
    """
    failures = failures.strip()
    names = [
        s["name"]
        for s in request.get("mcp_servers") or []
        if re.search(rf"(?:^|; ){re.escape(s['name'])}: ", failures)
    ]
    if len(names) == 1 and failures.startswith(f"{names[0]}: "):
        return f"The MCP server {names[0]!r} failed to start: {failures[len(names[0]) + 2 :]}."
    if names:
        listed = ", ".join(repr(name) for name in names)
        return (
            f"The MCP server{'s' if len(names) > 1 else ''} {listed} failed to start: {failures}."
        )
    return f"An MCP server failed to start: {failures}."


def _plan_limit_stop(thread_id: str, error: str | None) -> tuple[bool, str | None]:
    """Whether a Plan limit stopped a step whose turn did not complete, and when it resets if the
    conversation's last reading says. It did if that reading says a limit was reached, or an
    error the step printed names a Plan limit (Codex says "usage limit"). What the Agent merely
    says about a limit is not an error and is never looked at. The shapes are from the prototype,
    and the first real hit confirms them (ADR-0017).
    """
    path = _conversation_file(thread_id) if thread_id else None
    reading = _from_tail(path, _reached_of) if path else None
    if reading is not None and reading[0]:
        return True, reading[1]
    if error is not None and USAGE_LIMIT_MESSAGE.search(error):
        return True, (reading[1] if reading else None)
    return False, None


def _reached_of(line: bytes) -> tuple[bool, str | None] | None:
    """Of a `token_count` line: whether it says a limit was reached (`rate_limit_reached_type` set)
    and the reset time of the window that did, else of the fullest one. None for any other line.
    """
    record = _json(line.decode("utf-8", errors="replace"))
    payload = record.get("payload") if record else None
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    given = payload.get("rate_limits")
    given = given if isinstance(given, dict) else {}
    reached = given.get("rate_limit_reached_type")
    named = str(reached).lower() if reached else ""
    best: tuple[float, str] | None = None
    for key, words in (("primary", ("primary", "five", "5")), ("secondary", ("secondary", "week"))):
        window = given.get(key)
        resets = _time(window.get("resets_at")) if isinstance(window, dict) else None
        used = window.get("used_percent") if isinstance(window, dict) else None
        if not resets or not isinstance(used, int | float) or isinstance(used, bool):
            continue
        # A window the type names outranks any other; else the fullest one.
        rank = used + (1000 if any(w in named for w in words) else 0)
        if best is None or rank > best[0]:
            best = (rank, resets)
    return bool(reached), best[1] if best else None


def _ends_turn(event: dict[str, Any]) -> bool:
    return event.get("type") in ("turn.completed", "turn.failed")


def _structured(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _sum_tokens(turns: list[dict[str, Any]]) -> dict[str, int] | None:
    total: Counter[str] = Counter()
    found = False
    for turn in turns:
        tokens = _tokens(turn)
        if tokens is not None:
            found = True
            total.update(tokens)
    return dict(total) if found else None


def _login_failed(events: list[dict[str, Any]], stderr: str) -> bool:
    """Whether the login is what ended the step: the errors the stream ends with say so, or Codex
    never began as it was not logged in. An error that anything else followed was recovered from.
    """
    if not events:
        return bool(NOT_LOGGED_IN_MESSAGE.search(stderr))
    for event in reversed(events):
        if event.get("type") not in ("turn.failed", "error"):
            return False
        if message := _error_message(event):
            return bool(LOGIN_FAILED_MESSAGE.search(message))
    return False


def _error_text(events: list[dict[str, Any]]) -> str | None:
    for event in reversed(events):
        if event.get("type") in ("turn.failed", "error") and (message := _error_message(event)):
            return message
    return None


def _tail(text: str, length: int = 500) -> str:
    text = text.strip()
    return text if len(text) <= length else "…" + text[-length:]
