"""The Claude Code adapter's Agent step (ADR-0019): the builder, parser and judge that the
supervisor loads by path, and the small class cdeck uses to find them.

Only the standard library may be imported here, as the supervisor loads this file on its own.

The builder turns a request, which holds intent, into the profile of ADR-0013: an explicit list
of tools, no settings from the repository or the user, no hooks, and a cleaned environment. It
turns no Grant into a boundary. The whole process runs in cdeck's Sandbox (ADR-0057), which the
supervisor puts before the command with what `needs` declares, and Claude Code's own sandbox stays
on inside it, with one fixed profile, only to keep the login from the step's commands.
What of the user's it keeps are their enabled plugins and the one personal skill the step names,
which is copied into a plugin of its own, as `--setting-sources ""` would drop it.
"""

import json
import os
import re
import shutil
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

FORMAT = 1
GENTLE_SECONDS = 30.0
TERM_SECONDS = 10.0
TOOLS = ("Bash", "Read", "Edit", "Write", "Skill", "Agent")
WEB_TOOLS = ("WebFetch", "WebSearch")
SUMMARY_LENGTH = 160
# Where Claude Code keeps its login and your conversations, which no Grant may read, and what
# inside holds the skills and plugins a step may be granted.
CREDENTIAL_PATHS = {
    "~/.claude": ("skills", "plugins/cache", "plugins/marketplaces"),
    "~/.claude.json": (),
}
# What Claude Code's sandbox hides from the step's commands, in the `~/` form its settings need:
# those, and the other Agent's login.
HIDDEN_FROM_COMMANDS = (*CREDENTIAL_PATHS, "~/.codex")
# What Claude Code needs to reach: its API, and where it renews its login.
API_DOMAINS = ("api.anthropic.com", "*.anthropic.com", "platform.claude.com")
# Said to the supervisor: it wraps the MCP servers of the request for this adapter (ADR-0058).
TAKES_MCP_SERVERS = True
MCP_CONFIG = "mcp.json"
MCP_TIMEOUT_MS = "120000"  # two minutes
# Copied in each adapter and the Sandbox: ADR-0019 has them load by path, so none imports another.
FALLBACK_PATH = ("~/.local/bin", "/usr/local/bin", "/usr/bin", "/bin")
STEP_PLUGIN = "cdeck-step"
PLAN_LIMIT_MESSAGE = re.compile(
    r"(usage|session|weekly|5-hour|five-hour) limit (reached|hit|exceeded)", re.IGNORECASE
)
# What a run says to standard error when a sandbox, cdeck's (`srt`, `bwrap`) or Claude Code's own,
# could not start. A sandbox or a namespace named in passing, as by a command that failed, is not.
_FAILED = r"(fail(ed|ure)?|error|unavailable|not available|could not|couldn't|cannot|can't|unable)"
SANDBOX_MESSAGE = re.compile(
    r"\bbwrap\b|\bbubblewrap\b"
    r"|sandbox dependencies (are )?(not available|missing)"
    r"|failIfUnavailable"
    rf"|\bsandbox( (setup|initiali[sz]ation|startup|creation))?( is)? {_FAILED}"
    r"|(fail(ed)?|unable|could not|couldn't|cannot|can't) (to )?"
    r"(start|create|set up|initiali[sz]e|enter|spawn|launch|get) (the |a |its )?(\w+ )?"
    r"(sandbox|proxy|bridge)",
    re.IGNORECASE,
)


class AdapterError(Exception):
    """The step can't be set up, for a reason worth showing."""


class ClaudeCodeStepAdapter:
    """What cdeck asks of the adapter for an Agent step outside the supervisor's run of it."""

    display_name = "Claude Code"
    checks_skill_before_launch = False  # its `init` event shows an unknown skill at once
    offers_models = True
    gives_conversation_id = True  # `claude --session-id` is given one before launch
    credential_paths = CREDENTIAL_PATHS

    @property
    def module_path(self) -> str:
        """The file of the builder, parser and judge, which the supervisor loads."""
        return __file__

    def new_conversation_id(self) -> str:
        return str(uuid4())  # `claude --session-id` takes only a UUID

    def skill_invocation(self, skill: str) -> str:
        return f"/{skill} "


# --- the builder ---------------------------------------------------------------------------


def build(request: dict[str, Any], attempt_directory: str, temporary: str) -> dict[str, Any]:
    """What to run for the request: the command, its environment and directory, and what to
    clean up after it. `temporary` is the step's private directory, which the supervisor made and
    removes.
    """
    claude = shutil.which("claude")
    if claude is None:
        raise AdapterError("claude is not installed or not on cdeck's PATH.")
    directory = os.path.abspath(request["directory"])
    changes_files = bool(request.get("changes_files"))
    grants = request.get("grants") or {}
    limits = request.get("limits") or {}

    # A step that may not change files starts in an empty directory of its own and sees the
    # working directory as an added one, which Claude Code is told to keep read-only: made the
    # working directory itself, it makes every command fail.
    cwd = directory
    if not changes_files:
        cwd = os.path.join(temporary, "start")
        os.mkdir(cwd)

    task_files = request.get("task_files")
    servers = _servers(request)
    settings = _settings(
        directory,
        temporary,
        changes_files,
        _enabled_plugins(),
        task_files,
        servers,
        bool(grants.get("unix_sockets")),
        request.get("tasks_folder"),
    )
    settings_path = os.path.join(attempt_directory, "settings.json")
    _write_private_json(settings_path, settings, indent=1)

    # A Model step (ADR-0028) is given no tool at all, and with nothing to read has no use for
    # the working directory.
    no_tools = bool(request.get("no_tools"))
    tools = [] if no_tools else [*TOOLS, *(WEB_TOOLS if grants.get("web_tools") else ())]
    prompt = request["prompt"]
    skill = request.get("skill")
    plugin = _personal_skill(skill, temporary) if isinstance(skill, str) else None
    if plugin:
        # A personal skill wins over a plugin's of the same bare name, as it does in Claude Code.
        prompt = re.sub(
            rf"^/{re.escape(cast(str, skill))}(?=\s|$)", f"/{STEP_PLUGIN}:{skill}", prompt
        )
    argv = [
        # Its real path: the Sandbox can read that, not a link in a denied home.
        os.path.realpath(claude),
        "-p",
        "--output-format",
        "stream-json",
        "--input-format",
        "stream-json",  # the prompt is a user message, which keeps stdin open for more
        "--replay-user-messages",  # which echoes each one, with its id, as it is read in
        "--verbose",
        "--settings",
        settings_path,
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--tools",
        ",".join(tools),
        "--session-id",
        request["conversation_id"],
    ]
    if plugin:
        argv += ["--plugin-dir", plugin]
    if servers:
        # Only these servers: `--strict-mcp-config` keeps `.mcp.json` and the user's own out.
        config = os.path.join(attempt_directory, MCP_CONFIG)
        _write_private_json(config, {"mcpServers": {s["name"]: _server_config(s) for s in servers}})
        argv += ["--mcp-config", config]
    if not no_tools:
        argv += ["--add-dir", directory]
    if limits.get("usd"):
        argv += ["--max-budget-usd", str(limits["usd"])]
    if limits.get("turns"):
        argv += ["--max-turns", str(limits["turns"])]
    if request.get("model"):
        argv += ["--model", request["model"]]
    if request.get("thinking"):
        argv += ["--effort", request["thinking"]]
    if request.get("output_schema"):
        argv += ["--json-schema", json.dumps(request["output_schema"])]

    return {
        "argv": argv,
        "cwd": cwd,
        "env": _environment(temporary, grants, bool(servers)),
        "stdin": message(prompt),  # not an argument, which others could read
        "close_stdin_on": "turn_result",  # stdin stays open until the first turn has its result
        "gentle_signal": "SIGINT",  # which still has Claude Code report what it cost
        "gentle_seconds": GENTLE_SECONDS,
        "term_seconds": TERM_SECONDS,
    }


def _write_private_json(path: str, content: dict[str, Any], indent: int | None = None) -> None:
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(content, file, indent=indent)


def _servers(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The MCP servers the step names, each with its command wrapped by the supervisor."""
    servers = request.get("mcp_servers") or []
    if any("wrapped" not in server for server in servers):
        raise AdapterError("An MCP server was not wrapped by the Sandbox.")
    return servers


def _server_config(server: dict[str, Any]) -> dict[str, Any]:
    """One server of `--mcp-config`: the wrapped argv, and the `env` of its `srt` (only a
    `TMPDIR`): the server's own `env` is set inside its Sandbox, by the argv.
    """
    wrapped = server["wrapped"]
    command, *args = wrapped["argv"]
    return {"type": "stdio", "command": command, "args": args, "env": wrapped["env"]}


def needs(request: dict[str, Any], attempt_directory: str, temporary: str) -> dict[str, Any] | None:
    """What the Claude Code process needs, which no Grant can name, for cdeck's Sandbox to add to
    it alone (ADR-0057): its program, the settings file the builder wrote, its login and state, its
    API, its own sandbox's socket and its private temporary directory, which the Sandbox would
    otherwise point at its own. The settings file is read only, as a command could widen a Claude
    Code that reads its settings again. None for
    a Model step (ADR-0028), which runs no program of the Run and stays outside the Sandbox.
    """
    if request.get("no_tools"):
        return None
    claude = shutil.which("claude")
    if claude is None:
        raise AdapterError("claude is not installed or not on cdeck's PATH.")
    program = Path(os.path.realpath(claude)).parent
    install = program.parent if program.name == "versions" else program
    home = os.path.expanduser("~")
    config = os.path.join(home, ".claude")
    write = [config]
    env = {"TMPDIR": temporary, "CLAUDE_CODE_TMPDIR": temporary}
    # Claude Code saves `~/.claude.json` by renaming a new file over it, which leaves a mount of the
    # single file on a deleted one, and then its sandbox can't start a command (ADR-0057). On Linux
    # it is told to keep the file inside `~/.claude`. Elsewhere there is no such mount, and the
    # variable may change where the login is found.
    if sys.platform.startswith("linux"):
        env["CLAUDE_CONFIG_DIR"] = config
    else:
        write.append(os.path.join(home, ".claude.json"))
    return {
        "read": [
            str(install),
            os.path.join(attempt_directory, "settings.json"),
            *([os.path.join(attempt_directory, MCP_CONFIG)] if request.get("mcp_servers") else []),
        ],
        "write": write,
        "domains": list(API_DOMAINS),
        "unix_sockets": True,  # its own sandbox listens on one
        "env": env,
    }


def message(text: str, message_id: str | None = None) -> str:
    """One line of Claude Code's stream-json input: a user message with an id of its own, which
    is echoed back (`--replay-user-messages`, see `parse`) once it goes into the conversation. The
    prompt is one, with an id made here; the supervisor writes a Steering message as one, under
    the id cdeck gave it.
    """
    line = {
        "type": "user",
        "message": {"role": "user", "content": text},
        "parent_tool_use_id": None,
        "uuid": message_id or str(uuid4()),
    }
    return json.dumps(line) + "\n"


def _cache_directory(temporary: str) -> str:
    """The step's cache directory (`XDG_CACHE_HOME`), the one place both the environment and the
    settings take it from."""
    return os.path.join(temporary, "cache")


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


def _environment(
    temporary: str, grants: dict[str, Any], with_servers: bool = False
) -> dict[str, str]:
    """All the Agent inherits: no `TMUX`, no `ANTHROPIC_API_KEY`, no tokens, nothing that was in
    cdeck's own environment but what Claude Code needs to keep its login.
    """
    home = os.path.expanduser("~")
    path = [os.path.expanduser(entry) for entry in FALLBACK_PATH]
    for granted in grants.get("read", []):
        granted = os.path.expanduser(granted)
        path += [granted, os.path.join(granted, "bin")]
    environment = {
        "HOME": home,
        "USER": os.environ.get("USER", ""),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PATH": os.pathsep.join(path),
        "TMPDIR": temporary,
        "CLAUDE_CODE_TMPDIR": temporary,
        # The supervisor creates these directories.
        **_cache_variables(_cache_directory(temporary), grants.get("caches") or {}),
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        # With the working directory added, its CLAUDE.md and rules load as instructions.
        "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD": "1",
    }
    minutes = grants.get("command_minutes")
    if minutes:
        milliseconds = str(int(float(minutes) * 60_000))
        environment["BASH_DEFAULT_TIMEOUT_MS"] = milliseconds
        environment["BASH_MAX_TIMEOUT_MS"] = milliseconds
    if with_servers:
        # How long Claude Code waits for a server to start; a server installed by `uv run` on
        # every start can take tens of seconds (ADR-0058).
        environment["MCP_TIMEOUT"] = MCP_TIMEOUT_MS
    return {name: value for name, value in environment.items() if value}


def _enabled_plugins() -> dict[str, Any]:
    """The plugins the user has enabled, which `--setting-sources ""` would otherwise drop with
    their skills. Nothing else of the user's settings is taken.
    """
    try:
        text = (Path.home() / ".claude" / "settings.json").read_text(encoding="utf-8")
        plugins = json.loads(text).get("enabledPlugins")
    except (OSError, ValueError, AttributeError):
        return {}
    return plugins if isinstance(plugins, dict) else {}


def _personal_skill(skill: str, temporary: str) -> str | None:
    """A plugin in the step's temporary directory that holds only the personal skill of that bare
    name from `~/.claude/skills`, copied (a skill's folder is often a symlink), or None where
    there is no such skill. `--setting-sources ""` drops personal skills, and a plugin is how the
    one the step names is given back, without the user's other settings or skills.
    """
    if ":" in skill or skill in ("", ".", "..") or "/" in skill or "\\" in skill or "\0" in skill:
        return None
    source = Path.home() / ".claude" / "skills" / skill
    if not (source / "SKILL.md").is_file():
        return None
    plugin = Path(temporary) / "plugin"
    try:
        (plugin / ".claude-plugin").mkdir(parents=True)
        manifest = {
            "name": STEP_PLUGIN,
            "version": "1.0.0",
            "description": "The personal skill that an Agent step of cdeck names.",
        }
        (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest))
        shutil.copytree(
            source, plugin / "skills" / skill, symlinks=False, ignore_dangling_symlinks=True
        )
    except (OSError, shutil.Error) as error:
        raise AdapterError(
            f"The skill {skill!r} in ~/.claude/skills can't be copied: {error}"
        ) from error
    return str(plugin)


def _settings(
    directory: str,
    temporary: str,
    changes_files: bool,
    plugins: dict[str, Any],
    task_files: str | None = None,
    servers: list[dict[str, Any]] | None = None,
    unix_sockets: bool = False,
    tasks_folder: str | None = None,
) -> dict[str, Any]:
    """The settings of the step: which tools may do what, and Claude Code's own sandbox. What the
    commands reach is cdeck's Sandbox's to decide, from the Grants, so this one lets them reach
    anything the Sandbox allows, less the login. `unix_sockets` is the one Grant it follows: the
    outer Sandbox is always open to Unix sockets for Claude Code (its `needs` declares them), so
    only this layer's own seccomp filter can refuse them to a step that has no such Grant.
    """
    deny = [
        "Edit(**/.claude/**)",
        "Edit(**/.mcp.json)",
        "Edit(**/.codex/**)",
        "Edit(**/.agents/**)",
    ]
    allow = ["Bash"]
    for server in servers or []:
        # A `tools:` list narrows the step to those tools; without it, every tool of the server.
        for tool in server.get("tools") or ["*"]:
            allow.append(f"mcp__{server['name']}__{tool}")
    if changes_files:
        allow.append(f"Edit(/{directory}/**)")
    network: dict[str, Any] = {"allowedDomains": ["*"], "strictAllowlist": True}
    if unix_sockets:
        network["allowAllUnixSockets"] = True
    permissions: dict[str, Any] = {
        "blockWritesOutsideWorkingDirectories": True,
    }
    # The Read tool, which images and PDFs need, opens nothing outside the working directories,
    # whatever `allow` says. So each of these is made one, in the settings: one given by `--add-dir`
    # has its CLAUDE.md loaded as instructions, and an uploaded file must never be. A working
    # directory can be written, unless denied.
    read_only = [path for path in (task_files, tasks_folder) if path]
    if read_only:
        permissions["additionalDirectories"] = read_only
        deny += [f"Edit(/{path}/**)" for path in read_only]
    return {
        "enabledPlugins": plugins,
        "disableClaudeAiConnectors": True,
        "disableAllHooks": True,
        "disableBundledSkills": True,
        "autoMemoryEnabled": False,
        "permissions": {**permissions, "deny": deny, "allow": allow},
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": True,
            # Its proxy blocks every host unless one is allowed, so this lets cdeck's Sandbox
            # alone decide the network.
            "network": network,
            "filesystem": {
                "denyRead": list(HIDDEN_FROM_COMMANDS),
                # `_environment` points XDG_CACHE_HOME here, and Claude Code's own sandbox makes
                # it read-only otherwise (uv fails). The path is fixed by the adapter, never by a
                # Grant: Grants have no `write` key.
                "allowWrite": [_cache_directory(temporary)],
                # It is in the temporary directory, which its commands may write.
                **({"denyWrite": [tasks_folder]} if tasks_folder else {}),
            },
        },
    }


# --- the parser ----------------------------------------------------------------------------


def parse(line: str, request: dict[str, Any]) -> list[dict[str, Any]]:
    """cdeck's own events for one line of Claude Code's stream. A line that isn't an event, or
    is of a kind not known, gives none.
    """
    event = _json(line)
    if event is None:
        return []
    kind = event.get("type")
    if kind == "system" and event.get("subtype") == "init":
        events = [{"kind": "note", "text": "Claude Code started."}]
        # `init` comes again with each turn, but only the first is read. The request is one
        # object for all the lines of an Attempt, so it holds what has been seen.
        first = not request.get("_init_seen")
        request["_init_seen"] = True
        not_connected = _unconnected(event, request) if first else []
        if not_connected:
            events.append(
                {
                    "kind": "note",
                    "text": f"{_mcp_message(not_connected)}, so the step ends.",
                    "stop": True,
                    "ended_by": "mcp_unavailable",
                }
            )
        elif first and _unknown_skill(event, request):
            events.append(
                {
                    "kind": "note",
                    "text": f"There is no skill {request['skill']!r}, so the step ends.",
                    "stop": True,
                }
            )
        return events
    if kind == "assistant":
        return [said for block in _blocks(event) if (said := _assistant_event(block))]
    if kind == "user" and event.get("isReplay") and event.get("uuid"):
        return [{"kind": "user_message", "id": event["uuid"]}]
    if kind == "user":
        return [
            {
                "kind": "tool_result",
                "id": block.get("tool_use_id"),
                "status": "error" if block.get("is_error") else "ok",
            }
            for block in _blocks(event)
            if block.get("type") == "tool_result"
        ]
    if kind == "rate_limit_event":
        return [{"kind": "usage", "plan_limits": _plan_limits([event])}]
    if kind == "result":
        events = [
            {
                "kind": "permission_denial",
                "tool": denial.get("tool_name"),
                "summary": _summary(denial.get("tool_name", ""), denial.get("tool_input")),
            }
            for denial in event.get("permission_denials") or []
            if isinstance(denial, dict)
        ]
        events.append(
            {
                "kind": "usage",
                "cost_usd": event.get("total_cost_usd"),
                "turns": event.get("num_turns"),
                "tokens": _tokens(event),
            }
        )
        events.append({"kind": "turn_result"})
        return events
    return []


def _json(line: str) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _blocks(event: dict[str, Any]) -> list[dict[str, Any]]:
    content = (event.get("message") or {}).get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _assistant_event(block: dict[str, Any]) -> dict[str, Any] | None:
    if block.get("type") == "text" and block.get("text"):
        return {"kind": "text", "text": block["text"]}
    if block.get("type") == "tool_use":
        name = str(block.get("name", ""))
        return {
            "kind": "tool_use",
            "id": block.get("id"),
            "name": name,
            "summary": _summary(name, block.get("input")),
        }
    return None


def _summary(name: str, tool_input: Any) -> str:
    """One line on what a tool was asked to do."""
    detail = ""
    if isinstance(tool_input, dict):
        for key in ("command", "file_path", "path", "skill", "pattern", "url", "description"):
            if isinstance(tool_input.get(key), str):
                detail = tool_input[key]
                break
    text = f"{name} {detail}".strip()
    text = " ".join(text.split())
    return text if len(text) <= SUMMARY_LENGTH else text[: SUMMARY_LENGTH - 1] + "…"


def _tokens(result: dict[str, Any]) -> dict[str, int] | None:
    usage = result.get("usage")
    if not isinstance(usage, dict):
        return None
    return {
        name: int(usage[key])
        for name, key in (
            ("input", "input_tokens"),
            ("output", "output_tokens"),
            ("cache_read", "cache_read_input_tokens"),
            ("cache_creation", "cache_creation_input_tokens"),
        )
        if isinstance(usage.get(key), int | float)
    }


def _unconnected(init: dict[str, Any], request: dict[str, Any]) -> list[tuple[str, str]]:
    """The servers the step names that the init event does not report as `connected`, each with
    the status it reported (`not reported` if none). Servers the step did not name are not looked
    at: `--strict-mcp-config` leaves no others.
    """
    named = [s["name"] for s in request.get("mcp_servers") or []]
    reported = {
        str(s.get("name")): str(s.get("status"))
        for s in init.get("mcp_servers") or []
        if isinstance(s, dict)
    }
    return [
        (name, reported.get(name, "not reported"))
        for name in named
        if reported.get(name) != "connected"
    ]


def _mcp_message(not_connected: list[tuple[str, str]]) -> str:
    return "; ".join(
        f"The MCP server {name!r} is not connected (status: {status})"
        for name, status in not_connected
    )


def _skill_known(skill: str, names: list[str]) -> bool:
    return any(
        name == skill or (":" not in skill and name.split(":")[-1] == skill) for name in names
    )


def _unknown_skill(init: dict[str, Any], request: dict[str, Any]) -> bool:
    """Whether the step asks for a skill that the init event shows Claude Code doesn't have.
    Without it, `/name` is only text to Claude Code, which would spend on it.
    """
    skill = request.get("skill")
    names = [
        str(name).lstrip("/")
        for key in ("skills", "slash_commands")
        for name in (init.get(key) or [])
    ]
    return bool(skill) and bool(names) and not _skill_known(skill, names)


def _plan_limits(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The last reading of the Plan limits, as `{five_hour: {...}, seven_day: {...}}`. Its shape
    is only third-party documented, so every part is read as loosely as can be.
    """
    found: dict[str, Any] = {}
    for event in events:
        info = event.get("rate_limit_info")
        info = info if isinstance(info, dict) else event
        windows = info.get("unifiedWindows") or info.get("unified_windows")
        for key, name in (("five_hour", "five_hour"), ("seven_day", "seven_day")):
            window = windows.get(key) if isinstance(windows, dict) else None
            if isinstance(window, dict):
                found[name] = {
                    "utilization": window.get("utilization"),
                    "resets_at": _time(window.get("resetsAt")),
                }
        if info.get("status"):
            found["status"] = info["status"]
            found["resets_at"] = _time(info.get("resetsAt"))
    return found or None


def _time(value: Any) -> str | None:
    """A reset time as UTC text, whether it was given in seconds or in milliseconds."""
    if isinstance(value, str):
        return value
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    seconds = value / 1000 if value > 1e11 else value
    try:
        return datetime.fromtimestamp(seconds, UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


# --- the judge -----------------------------------------------------------------------------


def judge(
    lines: list[str],
    exit_code: int | None,
    ended_by: str | None,
    stderr: str,
    request: dict[str, Any],
) -> dict[str, Any]:
    """How the Attempt ended, from what the Agent printed and how it exited. Claude Code reports
    `success` for commands that were denied or never ran, so the exit code and the result's
    `subtype` are not enough: a step succeeded only if it printed a result that says so, with
    the structured output asked for.
    """
    events = [e for e in (_json(line) for line in lines) if e is not None]
    init = next(
        (e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None
    )
    # Each turn of the Agent ends with a result, and a Steering message may make more than one.
    results = [e for e in events if e.get("type") == "result"]
    result = results[-1] if results else None
    limit_events = [e for e in events if e.get("type") == "rate_limit_event"]
    facts = _facts(results, init, limit_events)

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
    if init is not None and (not_connected := _unconnected(init, request)):
        return outcome("failed", "mcp_unavailable", message=_mcp_message(not_connected) + ".")
    if init is not None and _unknown_skill(init, request):
        return outcome(
            "failed", "unknown_skill", message=f"There is no skill {request['skill']!r}."
        )
    stopped, reset = _plan_limit_stop(limit_events, result)
    if stopped:
        return outcome("stopped_by_plan_limit", reset=reset)
    if result is None:
        if exit_code not in (None, 0) and SANDBOX_MESSAGE.search(stderr):
            return outcome("failed", "sandbox_unavailable", message=_tail(stderr))
        if exit_code is None or exit_code < 0 or exit_code in (130, 137, 143):
            return outcome("failed", "interrupted")
        return outcome("failed", "error_result", message=_tail(stderr))
    subtype = result.get("subtype")
    if subtype == "error_max_turns":
        return outcome("failed", "turn_limit")
    if subtype == "error_max_budget_usd":
        return outcome("failed", "spend_limit")
    if _login_failed(events, result):
        return outcome("failed", "login_failed", message=_error_text(result) or _tail(stderr))
    if subtype != "success" or result.get("is_error") or exit_code not in (0, None):
        return outcome("failed", "error_result", message=_error_text(result) or _tail(stderr))
    if request.get("output_schema") and not isinstance(facts["structured_output"], dict):
        return outcome("failed", "no_structured_output")
    return outcome("succeeded")


def _login_failed(events: list[dict[str, Any]], result: dict[str, Any]) -> bool:
    """Whether the Attempt's last turn failed because of the login: its result says so, or the
    last assistant message of that turn that is no subagent's. Never its text, nor an `api_retry`,
    which a turn may recover from.
    """
    if not result.get("is_error"):
        return False
    if result.get("api_error_type") == "authentication_error":
        return True
    error = None
    for event in events:
        if event is result:
            break
        if event.get("type") == "result":
            error = None
        elif event.get("type") == "assistant" and event.get("parent_tool_use_id") is None:
            error = event.get("error")
    return error == "authentication_failed"


def _sum_tokens(results: list[dict[str, Any]]) -> dict[str, int] | None:
    """The tokens of the Attempt: those of each turn's result, added up. Unlike `total_cost_usd`,
    a result's `usage` is of its own turn (measured on 2.1.345 with two messages on
    one open stdin: the second result held `input_tokens` 2 and `output_tokens` 77, the size of
    its own reply alone, where a running total would have held 4 and 80 or more).
    """
    total: Counter[str] = Counter()
    found = False
    for result in results:
        tokens = _tokens(result)
        if tokens is not None:
            found = True
            total.update(tokens)
    return dict(total) if found else None


def _facts(
    results: list[dict[str, Any]], init: dict[str, Any] | None, limit_events: list[dict[str, Any]]
) -> dict[str, Any]:
    result = results[-1] if results else {}
    durations = [r["duration_ms"] for r in results if isinstance(r.get("duration_ms"), int | float)]
    turns = [r["num_turns"] for r in results if isinstance(r.get("num_turns"), int | float)]
    denials = [
        {
            "tool": d.get("tool_name"),
            "summary": _summary(d.get("tool_name", ""), d.get("tool_input")),
        }
        for r in results
        for d in r.get("permission_denials") or []
        if isinstance(d, dict)
    ]
    return {
        "conversation_id": result.get("session_id") or (init or {}).get("session_id"),
        # The last turn's alone, as a single-turn step's is: a turn without one fails the
        # Attempt, and an earlier turn's is never taken in its place (ADR-0027).
        "structured_output": result.get("structured_output"),
        "final_text": result.get("result") if isinstance(result.get("result"), str) else None,
        "turns": sum(turns) if turns else None,
        "duration_ms": sum(durations) if durations else None,
        # Claude Code's `total_cost_usd` is the cost so far of the whole conversation, not of
        # the turn (measured on 2.1.341: a later, shorter turn reports more than an earlier,
        # longer one), so the last result holds the Attempt's. Never zero when it is not known:
        # a step ended before its result has no cost to show.
        "cost_usd": result.get("total_cost_usd"),
        "tokens": _sum_tokens(results),
        "permission_denials": denials,
        # The reading nearest the start of the step, and the last one. Their difference is not
        # the step's own use, since the user's Sessions draw on the same limits.
        "plan_limits_start": _plan_limits(limit_events[:1]),
        "plan_limits": _plan_limits(limit_events),
    }


def _plan_limit_stop(
    limit_events: list[dict[str, Any]], result: dict[str, Any] | None
) -> tuple[bool, str | None]:
    """Whether a Plan limit stopped the step, and the time it resets if that is known. It did if
    a limit event was rejected, or the step's own words say so and it gave no structured output,
    whatever the exit code.
    """
    for event in reversed(limit_events):
        info = event.get("rate_limit_info")
        info = info if isinstance(info, dict) else event
        if info.get("status") == "rejected":
            return True, _time(info.get("resetsAt"))
    text = (result or {}).get("result")
    if (
        isinstance(text, str)
        and not isinstance((result or {}).get("structured_output"), dict)
        and PLAN_LIMIT_MESSAGE.search(text)
    ):
        return True, None
    return False, None


def _error_text(result: dict[str, Any]) -> str | None:
    errors = result.get("errors")
    if isinstance(errors, list) and errors:
        return _tail("; ".join(str(e) for e in errors))
    return _tail(result["result"]) if isinstance(result.get("result"), str) else None


def _tail(text: str, length: int = 500) -> str:
    text = text.strip()
    return text if len(text) <= length else "…" + text[-length:]
