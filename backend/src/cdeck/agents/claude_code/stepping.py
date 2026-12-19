"""The Claude Code adapter's Agent step (ADR-0019): the builder, parser and judge that the
supervisor loads by path, and the small class cdeck uses to find them.

Only the standard library may be imported here, as the supervisor loads this file on its own.

The builder turns a request, which holds intent, into the profile of ADR-0013 as the containment
prototype found it to hold: Claude Code's sandbox, an explicit list of tools, a private temporary
directory, no settings from the repository or the user, no hooks, and a cleaned environment.
What of the user's it keeps are their enabled plugins and the one personal skill the step names,
which is copied into a plugin of its own, as `--setting-sources ""` would drop it.
"""

import json
import os
import re
import shutil
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

FORMAT = 1
GENTLE_SECONDS = 30.0
TERM_SECONDS = 10.0
TOOLS = ("Bash", "Read", "Edit", "Write", "Skill", "Agent")
WEB_TOOLS = ("WebFetch", "WebSearch")
# Files that Claude Code's sandbox leaves empty in a directory it ran in when it is killed hard.
PLACEHOLDERS = (
    ".bashrc",
    ".bash_profile",
    ".zshrc",
    ".zprofile",
    ".profile",
    ".gitconfig",
    ".gitmodules",
    ".ripgreprc",
    ".mcp.json",
)
SUMMARY_LENGTH = 160
# What commands may not read: the places other programs keep their files and sockets.
DENIED_READS = ("/tmp", "/run", "/var", "/mnt", "/media", "/srv", "~/.claude/session-env")
# Where Claude Code keeps its login and your conversations, which no Grant may read, and what
# inside holds the skills and plugins a step may be granted.
CREDENTIAL_PATHS = {
    "~/.claude.json": (),
    "~/.claude": ("skills", "plugins/cache", "plugins/marketplaces"),
}
FALLBACK_PATH = ("~/.local/bin", "/usr/local/bin", "/usr/bin", "/bin")
STEP_PLUGIN = "cdeck-step"
PLAN_LIMIT_MESSAGE = re.compile(
    r"(usage|session|weekly|5-hour|five-hour) limit (reached|hit|exceeded)", re.IGNORECASE
)
# What a Claude Code run that cannot use its sandbox says to standard error, before any call.
SANDBOX_MESSAGE = re.compile(r"sandbox", re.IGNORECASE)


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

    common = _common_git_directory(directory)
    # A step that may not change files starts in an empty directory of its own and sees the
    # working directory as an added one, which Claude Code is told to keep read-only: made the
    # working directory itself, it makes every command fail.
    cwd = directory
    if not changes_files:
        cwd = os.path.join(temporary, "start")
        os.mkdir(cwd)

    task_files = request.get("task_files")
    settings = _settings(
        directory, changes_files, grants, temporary, common, _enabled_plugins(), task_files
    )
    settings_path = os.path.join(attempt_directory, "settings.json")
    with open(os.open(settings_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(settings, file, indent=1)

    # A Model step (ADR-0028) is given no tool at all, and with nothing to read has no use for
    # the working directory.
    no_tools = bool(request.get("no_tools"))
    tools = [] if no_tools else [*TOOLS, *(WEB_TOOLS if grants.get("web_tools") else ())]
    prompt = request["prompt"]
    skill = request.get("skill")
    plugin = _personal_skill(skill, temporary) if isinstance(skill, str) else None
    if plugin:
        # A personal skill wins over a plugin's of the same bare name, as it does in Claude Code.
        prompt = re.sub(rf"^/{re.escape(skill)}(?=\s|$)", f"/{STEP_PLUGIN}:{skill}", prompt)
    argv = [
        claude,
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
    if not no_tools:
        argv += ["--add-dir", directory]
    if limits.get("usd"):
        argv += ["--max-budget-usd", str(limits["usd"])]
    if limits.get("turns"):
        argv += ["--max-turns", str(limits["turns"])]
    if request.get("model"):
        argv += ["--model", request["model"]]
    if request.get("output_schema"):
        argv += ["--json-schema", json.dumps(request["output_schema"])]

    return {
        "argv": argv,
        "cwd": cwd,
        "env": _environment(temporary, grants),
        "stdin": message(prompt),  # not an argument, which others could read
        "close_stdin_on": "turn_result",  # stdin stays open until the first turn has its result
        "gentle_signal": "SIGINT",  # which still has Claude Code report what it cost
        "gentle_seconds": GENTLE_SECONDS,
        "term_seconds": TERM_SECONDS,
        "cleanup_empty_files": _left_behind(directory, common),
    }


def sandbox(request: dict[str, Any], home: str, temporary: str) -> dict[str, Any]:
    """What to put before a Verify command to run it under what the step's Agent's commands had
    (ADR-0052): `srt`, the sandbox runtime that Claude Code's own sandbox is, with its settings
    written in `home`.
    """
    srt = shutil.which("srt")
    if srt is None:
        raise AdapterError(
            "srt is not installed or not on cdeck's PATH. Install it with "
            "`npm install -g @anthropic-ai/sandbox-runtime`."
        )
    script = os.path.realpath(srt)
    argv, package = [script], None
    if script.endswith(".js"):  # `node` of cdeck's own: the cleaned PATH may have none
        node = shutil.which("node")
        if node is None:
            raise AdapterError("node, which runs srt, is not on cdeck's PATH.")
        # Its helper that blocks unix sockets runs inside the sandbox, from its package.
        argv, package = [node, script], os.path.dirname(os.path.dirname(script))
    directory = os.path.abspath(request["directory"])
    grants = request.get("grants") or {}
    common = _common_git_directory(directory)
    settings = _verify_settings(
        directory, grants, temporary, common, package, request.get("task_files")
    )
    settings_path = os.path.join(home, "srt-settings.json")
    with open(os.open(settings_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(settings, file, indent=1)
    return {
        "argv": [*argv, "--settings", settings_path, "--"],
        "env": _environment(temporary, grants),
        "cleanup_empty_files": _left_behind(directory, common),
    }


def _left_behind(directory: str, common: str) -> list[str]:
    """The empty files that the sandbox leaves when it is killed hard."""
    locks = ("config.lock", "config.worktree.lock") if common else ()
    return [
        *(os.path.join(directory, name) for name in PLACEHOLDERS),
        *(os.path.join(common, name) for name in locks),
    ]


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


def _environment(temporary: str, grants: dict[str, Any]) -> dict[str, str]:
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
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        # With the working directory added, its CLAUDE.md and rules load as instructions.
        "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD": "1",
    }
    minutes = grants.get("command_minutes")
    if minutes:
        milliseconds = str(int(float(minutes) * 60_000))
        environment["BASH_DEFAULT_TIMEOUT_MS"] = milliseconds
        environment["BASH_MAX_TIMEOUT_MS"] = milliseconds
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
    changes_files: bool,
    grants: dict[str, Any],
    temporary: str,
    common: str,
    plugins: dict[str, Any],
    task_files: str | None = None,
) -> dict[str, Any]:
    allow = ["Bash", *(WEB_TOOLS if grants.get("web_tools") else ())]
    deny = [
        "Edit(**/.claude/**)",
        "Edit(**/.mcp.json)",
        "Edit(**/.codex/**)",
        "Edit(**/.agents/**)",
    ]
    read = [temporary, *(os.path.expanduser(path) for path in grants.get("read", []))]
    network = _network(grants)
    filesystem: dict[str, Any] = {
        "denyRead": [*DENIED_READS, os.path.join(temporary, "cc-socks")],
    }
    if changes_files:
        allow.append(f"Edit(/{directory}/**)")
        filesystem["denyWrite"] = _protected(directory)
    else:
        filesystem["denyWrite"] = [directory]
        if common:
            read.append(common)
    permissions: dict[str, Any] = {
        "blockReadsOutsideWorkingDirectories": True,
        "blockWritesOutsideWorkingDirectories": True,
    }
    if task_files:
        # `allowRead` is for commands only, and the Read tool, which images and PDFs need, opens
        # nothing outside the working directories, whatever `allow` says. So this is made one, in
        # the settings: one given by `--add-dir` has its CLAUDE.md loaded as instructions, and an
        # uploaded file must never be. A working directory can be written, unless denied.
        permissions["additionalDirectories"] = [task_files]
        deny.append(f"Edit(/{task_files}/**)")
        filesystem["denyWrite"].append(task_files)
        read.append(task_files)
    filesystem["allowRead"] = read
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
            "network": network,
            "filesystem": filesystem,
        },
    }


def _network(grants: dict[str, Any]) -> dict[str, Any]:
    network: dict[str, Any] = {
        "allowedDomains": list(grants.get("domains", [])),
        "strictAllowlist": True,
    }
    if grants.get("unix_sockets"):
        network["allowAllUnixSockets"] = True  # which turns the seccomp filter off
    return network


def _protected(directory: str) -> list[str]:
    """The Agent configuration in the working directory, which no command may write."""
    return [os.path.join(directory, name) for name in (".claude", ".mcp.json", ".codex", ".agents")]


def _verify_settings(
    directory: str,
    grants: dict[str, Any],
    temporary: str,
    common: str,
    package: str | None,
    task_files: str | None,
) -> dict[str, Any]:
    """The settings of `srt` for a step that changes files. It lets commands read whatever is not
    denied, where Claude Code is told to block what is outside the working directories, so the
    home directories are denied here, and what may be read in them is allowed again.
    """
    read = [os.path.abspath(os.path.expanduser(path)) for path in grants.get("read", [])]
    written = [directory, temporary, *([common] if common else [])]
    deny_write = _protected(directory)
    if task_files:
        read.append(task_files)
        deny_write.append(task_files)
    settings: dict[str, Any] = {
        "network": {**_network(grants), "deniedDomains": []},
        "filesystem": {
            "denyRead": [
                *DENIED_READS,
                *(os.path.expanduser(path) for path in ("~", "/home", "/root", "/Users")),
            ],
            "allowRead": [*written, *read, *([package] if package else [])],
            "allowWrite": written,
            "denyWrite": deny_write,
        },
    }
    ripgrep = shutil.which("rg")  # which `srt` needs, and may not find in the cleaned PATH
    if ripgrep:
        settings["ripgrep"] = {"command": ripgrep}
    return settings


def _common_git_directory(directory: str) -> str:
    """The `.git` directory shared by the working directory's Worktrees, or '' without one."""
    try:
        dot_git = Path(directory) / ".git"
        if dot_git.is_dir():
            return str(dot_git)
        pointer = dot_git.read_text(encoding="utf-8").strip()
        git_dir = Path(directory, pointer.removeprefix("gitdir:").strip())
        common = git_dir / "commondir"
        if common.is_file():
            return str((git_dir / common.read_text(encoding="utf-8").strip()).resolve())
        return str(git_dir.resolve())
    except (OSError, ValueError):
        return ""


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
        if first and _unknown_skill(event, request):
            events.append(
                {
                    "kind": "note",
                    "text": f"There is no skill {request['skill']!r}, so the step ends.",
                    "stop": True,
                }
            )
        return events
    if kind == "assistant":
        return [_assistant_event(block) for block in _blocks(event) if _assistant_event(block)]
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
    if subtype != "success" or result.get("is_error") or exit_code not in (0, None):
        return outcome("failed", "error_result", message=_error_text(result) or _tail(stderr))
    if request.get("output_schema") and not isinstance(facts["structured_output"], dict):
        return outcome("failed", "no_structured_output")
    return outcome("succeeded")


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
