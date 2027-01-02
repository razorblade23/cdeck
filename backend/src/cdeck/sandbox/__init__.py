"""The Sandbox: what cdeck runs the programs of a Run in (ADR-0057).

It is given what a program may reach (`Reach`) and the program's private temporary directory and
home, and gives back what to put before the program's argv, the environment to run it with and
the files to clean up after it. Callers own running, timing, cancelling and reading output.

Its one backend is built on `srt`, Anthropic's sandbox runtime. This module is one file that
imports only the standard library, so that the supervisor can load it by path after cdeck has gone,
as it does an adapter (ADR-0019, ADR-0015).
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any, NamedTuple

# What commands may not read: the places other programs keep their files and sockets.
DENIED_READS = ("/tmp", "/run", "/var", "/mnt", "/media", "/srv", "~/.claude/session-env")
HOME_DIRECTORIES = ("~", "/home", "/root", "/Users")
# What Agent configuration in the directory no program may write.
PROTECTED_NAMES = (".claude", ".mcp.json", ".codex", ".agents")
# What `srt` itself denies under a protected name. They go before it in `denyWrite`: `srt` places
# a placeholder for each absent path in order, and under a read-only `.claude` it can't.
SRT_DENIES_UNDER_PROTECTED = (".claude/commands", ".claude/agents")
# Copied in each adapter: ADR-0019 has the Sandbox and the adapters load by path, so none imports.
FALLBACK_PATH = ("~/.local/bin", "/usr/local/bin", "/usr/bin", "/bin")
# `srt` sets `NO_PROXY` to the private ranges, so that a client skips its proxy for a container's
# address and finds no route (its network is unshared). This runs inside it and narrows it to
# loopback, so a granted `IP:port` goes through the proxy. Setting it in the environment doesn't
# survive: `srt` overwrites it.
NARROW_NO_PROXY = 'NO_PROXY=localhost,127.0.0.1,::1 no_proxy=localhost,127.0.0.1,::1 exec "$@"'
# Notes, in the file it is given, that the Sandbox has started, then runs the program. In a
# subshell, as a file that can't be made would end `sh` itself.
NOTE_START = '(: > "$1") 2>/dev/null; shift; exec "$@"'
# How long `node` may take to say where it is. It answers at once, but a version manager's shim may
# try to install a version first.
NODE_SECONDS = 10.0
# What `srt` needs on PATH, besides itself: ripgrep everywhere, and on Linux its sandbox's programs.
REQUIRED_PROGRAMS = ("rg", *(("bwrap", "socat") if sys.platform.startswith("linux") else ()))
# Files that the backend leaves empty in a directory it ran in when it is killed hard.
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


class SandboxError(Exception):
    """The Sandbox can't start, and the message names what is missing."""


class Reach(NamedTuple):
    """What one program may reach, and nothing else."""

    directory: str
    writable: bool  # whether the directory may be written
    git_directory: str  # the `.git` shared by the directory's Worktrees, or ''
    task_files: str | None  # read only (ADR-0041)
    read: tuple[str, ...]  # granted `read` paths
    domains: tuple[str, ...]  # granted `domains`, which may name `IP:port`
    unix_sockets: bool
    tasks_folder: str | None = None  # read only, though in the temporary directory (ADR-0089)


class Needs(NamedTuple):
    """What an Agent's own process needs to run, which no Grant can name. It is given to the
    Agent process only, never to a Verify command or an MCP server (ADR-0057).
    """

    read: tuple[str, ...]  # the Agent's program and what it reads
    write: tuple[str, ...]  # its login and state, which it must write
    domains: tuple[str, ...]  # its API
    unix_sockets: bool  # whether its own sandbox needs to make a socket
    # Set on the program after `srt`, which overwrites `TMPDIR` and would any other it was given.
    env: tuple[tuple[str, str], ...]


def needs_of(declared: dict[str, Any]) -> Needs:
    """The needs an adapter declares: `read`, `write`, `domains`, `unix_sockets`, `env` and `node`,
    for an Agent that is a script of it: the directory it is found in and that of the real one are
    then readable, if there is one. Raises `SandboxError` if `node` can't say where it is.
    """
    read = list(declared.get("read", []))
    if declared.get("node") and (found := shutil.which("node")):
        read += [os.path.dirname(found), os.path.dirname(_real_node(found))]
    return Needs(
        read=tuple(dict.fromkeys(read)),
        write=tuple(declared.get("write", [])),
        domains=tuple(declared.get("domains", [])),
        unix_sockets=bool(declared.get("unix_sockets")),
        env=tuple((str(k), str(v)) for k, v in (declared.get("env") or {}).items()),
    )


def reach_of(request: dict[str, Any]) -> Reach:
    """The reach that a request, as of an Agent step or a Verify command, asks for: its
    directory, whether the step may change it (a Verify command's request says nothing: it may),
    its step's Grants and its Task's files.
    """
    directory = os.path.abspath(request["directory"])
    grants = request.get("grants") or {}
    return Reach(
        directory=directory,
        writable=bool(request.get("changes_files", True)),
        git_directory=_common_git_directory(directory),
        task_files=request.get("task_files"),
        tasks_folder=request.get("tasks_folder"),
        read=tuple(os.path.abspath(os.path.expanduser(p)) for p in grants.get("read", [])),
        domains=tuple(grants.get("domains", [])),
        unix_sockets=bool(grants.get("unix_sockets")),
    )


def wrap(
    reach: Reach,
    home: str,
    temporary: str,
    needs: Needs | None = None,
    command_minutes: float | None = None,
    caches: dict[str, str] | None = None,
) -> dict[str, Any]:
    """What to run a program with: `argv` to put before it, `cleanup_empty_files` and, for a
    program with no `needs`, `env`, and for one with them `started_file`, which is there once the
    Sandbox has started. The backend's settings are written in `home`. `needs` is the
    Agent's, for its process alone, and its environment is its adapter's, so none is given for
    it. `command_minutes` is how long a command of Claude Code may run, and `caches` names the
    variables that point into the program's private cache (of a step's Grants). Raises
    `SandboxError` if it can't be started: `srt`, `node` for it, or a program of
    `REQUIRED_PROGRAMS` is missing, or `node` can't be run.
    """
    srt = shutil.which("srt")
    if srt is None:
        raise SandboxError(
            "srt is not installed or not on cdeck's PATH. Install it with "
            "`npm install -g @anthropic-ai/sandbox-runtime`."
        )
    script = os.path.realpath(srt)
    argv, package = [script], None
    if script.endswith(".js"):  # `node` of cdeck's own: the cleaned PATH may have none
        node = _node_for_srt()
        # Its helper that blocks unix sockets runs inside the sandbox, from its package.
        argv, package = [node, script], os.path.dirname(os.path.dirname(script))
    for program in REQUIRED_PROGRAMS:
        if shutil.which(program) is None:
            raise SandboxError(f"{program}, which srt needs, is not on cdeck's PATH.")
    settings_path = os.path.join(home, "srt-settings.json")
    settings = _settings(reach, temporary, package, needs)
    with open(os.open(settings_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(settings, file, indent=1)
    started_file = os.path.join(temporary, "sandbox-started")
    inside: list[str] = []
    if needs:
        inside = ["env", *(f"{name}={value}" for name, value in needs.env)]
        inside += ["/bin/sh", "-c", NOTE_START, "cdeck-started", started_file]
    spec: dict[str, Any] = {
        "argv": [
            *argv,
            "--settings",
            settings_path,
            "--",
            "/bin/sh",
            "-c",
            NARROW_NO_PROXY,
            "cdeck-sandbox",
            *inside,
        ],
        "cleanup_empty_files": _left_behind(reach),
    }
    if needs is None:
        spec["env"] = _environment(reach, temporary, command_minutes, caches or {})
    else:
        spec["started_file"] = started_file
    return spec


def wrap_server(
    server: dict[str, Any], directory: str, scratch: str, unset: Iterable[str] = ()
) -> dict[str, Any]:
    """An MCP server's command, wrapped with the server's own Grants (ADR-0058): `argv` to run,
    and `env` for whoever starts it: only a `TMPDIR` of its own, for `srt` itself. The server's
    own `env` (literal) is set after `srt`, inside its Sandbox, never on `srt`, a node process
    outside it, where `NODE_OPTIONS` or `LD_PRELOAD` would run code with the Agent's reach.
    `server` holds
    `command`, `env` and `grants` (of which `domains`, `read` and `unix_sockets` count).
    The directory is read only to the server, whether or not its step changes files, and it runs
    there. `scratch` is a directory of its own, in the step's private one, that holds its
    settings and its private temporary directory and home. `unset` names the variables of the
    step's own `caches`, which the Agent would pass on: they point into the step's cache, which the
    server can't write. Raises `SandboxError` as `wrap` does.
    """
    grants = server.get("grants") or {}
    directory = os.path.abspath(directory)
    reach = Reach(
        directory=directory,
        writable=False,
        git_directory=_common_git_directory(directory),
        task_files=None,
        read=tuple(os.path.abspath(os.path.expanduser(p)) for p in grants.get("read", [])),
        domains=tuple(grants.get("domains", [])),
        unix_sockets=bool(grants.get("unix_sockets")),
    )
    temporary = os.path.join(scratch, "tmp")
    home = os.path.join(temporary, "home")
    os.makedirs(home, mode=0o700, exist_ok=True)
    for cache in ("cache", os.path.join("cache", "npm")):  # each gets the mode, as a leaf
        os.makedirs(os.path.join(temporary, cache), mode=0o700, exist_ok=True)
    spec = wrap(reach, scratch, temporary)
    environment = {
        name: value
        for name, value in spec["env"].items()
        if not name.startswith(("CLAUDE_CODE_", "BASH_"))
    }
    environment["HOME"] = home
    environment.update((str(k), str(v)) for k, v in (server.get("env") or {}).items())
    return {
        "argv": [
            *spec["argv"],
            "env",
            "-C",  # the server runs in the directory, as the file says
            directory,
            *(f"--unset={name}" for name in unset),
            *(f"{name}={value}" for name, value in environment.items()),
            *server["command"],
        ],
        # What the server's `srt` itself is started with. Its `TMPDIR` is the server's own: `srt`
        # makes its bridge sockets there, and nested inside an Agent's Sandbox the Agent's own is
        # not visible to the server's, which then reaches no network at all.
        "env": {"TMPDIR": temporary},
    }


def with_servers(declared: dict[str, Any], servers: list[dict[str, Any]]) -> dict[str, Any]:
    """An Agent's declared needs plus what its servers' reach needs the Agent's own Sandbox to
    allow, as the Agent starts them already wrapped, inside it (ADR-0057 addendum, 5): their
    `domains`, `read` paths and `unix_sockets`, and for `srt` to start again inside, the server's
    `node`, the `srt` package and a real `rg`, readable. Unchanged for no servers.
    """
    if not servers:
        return declared
    read, domains = list(declared.get("read", [])), list(declared.get("domains", []))
    for server in servers:
        grants = server.get("grants") or {}
        read += [os.path.abspath(os.path.expanduser(p)) for p in grants.get("read", [])]
        domains += grants.get("domains", [])
    srt = shutil.which("srt")
    if srt is None:
        raise SandboxError(
            "srt is not installed or not on cdeck's PATH. Install it with "
            "`npm install -g @anthropic-ai/sandbox-runtime`."
        )
    script = os.path.realpath(srt)
    if script.endswith(".js"):
        node = _node_for_srt()
        read += [
            os.path.dirname(os.path.dirname(script)),
            os.path.dirname(os.path.dirname(node)),
        ]
    else:
        read.append(script)
    ripgrep = shutil.which("rg")
    if ripgrep is None:
        raise SandboxError("rg, which srt needs, is not on cdeck's PATH.")
    read.append(os.path.realpath(ripgrep))
    sockets = declared.get("unix_sockets") or any(
        (s.get("grants") or {}).get("unix_sockets") for s in servers
    )
    return {
        **declared,
        "read": list(dict.fromkeys(read)),
        "domains": list(dict.fromkeys(domains)),
        "unix_sockets": bool(sockets),
    }


def _node_for_srt() -> str:
    """The real `node` to run `srt` with. Raises `SandboxError` if there is none, or it can't say
    where it is.
    """
    found = shutil.which("node")
    if found is None:
        raise SandboxError("node, which runs srt, is not on cdeck's PATH.")
    return _real_node(found)


def _real_node(found: str) -> str:
    """The program behind the `node` found on PATH, which may be a version manager's shim: it picks
    a version by the directory or PATH it is run with, and finds none in a step's cleaned
    environment. So it is asked here, in cdeck's own, which needs no knowledge of any version
    manager. Links are followed, as the one on PATH may be where a nested `srt` can't see it.
    """
    try:
        process = subprocess.Popen(
            [found, "-p", "process.execPath"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="surrogateescape",  # a path need not be UTF-8
            start_new_session=True,  # to end all it started, if it takes too long
        )
    except OSError as error:
        raise _node_error(found, "can't be run", str(error)) from error
    with process:
        try:
            out, err = process.communicate(timeout=NODE_SECONDS)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            out = err = ""
            with contextlib.suppress(subprocess.TimeoutExpired):
                out, err = process.communicate(timeout=1)
            why = f"gave no answer in {NODE_SECONDS:g} seconds"
            raise _node_error(found, why, err or out) from None
    if process.returncode != 0:
        raise _node_error(found, "can't be run", err or out)
    lines = out.split("\n")
    real = next((line for line in reversed(lines) if line.strip()), "")  # after what a shim says
    if not os.path.isabs(real) or not os.access(real, os.X_OK):
        raise _node_error(found, "didn't say where the real node is", err or out)
    return os.path.realpath(real)


def _node_error(found: str, why: str, printed: str) -> SandboxError:
    said = printed.encode(errors="replace").decode().strip()[-500:]
    return SandboxError(
        f"The node on cdeck's PATH, {found}, {why}{f': {said}' if said else ''}\n"
        "Put a real node on cdeck's PATH, ahead of any version manager's shim, and restart cdeck."
    )


class _Allowed(NamedTuple):
    """What a program may reach, whole: its `Reach` and its Agent's `Needs`, merged."""

    read: list[str]
    write: list[str]
    domains: list[str]
    unix_sockets: bool
    nested_namespaces: bool  # whether an Agent's own sandbox runs inside


def _allowed(reach: Reach, temporary: str, needs: Needs | None) -> _Allowed:
    """The one place where a program's `Reach` and its Agent's `Needs` are merged."""
    own = needs or Needs((), (), (), False, ())
    write = [temporary, *([reach.directory] if reach.writable else [])]
    if reach.git_directory and reach.writable:
        write.append(reach.git_directory)
    read = [*write, *reach.read, *([] if reach.writable else [reach.directory])]
    if reach.git_directory and not reach.writable:
        read.append(reach.git_directory)
    if reach.task_files:
        read.append(reach.task_files)
    return _Allowed(
        read=[*read, *own.read, *own.write],
        write=[*write, *own.write],
        domains=[*reach.domains, *own.domains],
        unix_sockets=reach.unix_sockets or own.unix_sockets,
        nested_namespaces=needs is not None,
    )


def _settings(
    reach: Reach, temporary: str, package: str | None, needs: Needs | None
) -> dict[str, Any]:
    """The settings of `srt`. It lets programs read whatever is not denied, so the home
    directories are denied here, and what may be read in them is allowed again.
    """
    allowed = _allowed(reach, temporary, needs)
    deny_write = [
        os.path.join(reach.directory, name)
        for name in (*SRT_DENIES_UNDER_PROTECTED, *PROTECTED_NAMES)
    ]
    if reach.task_files:
        deny_write.append(reach.task_files)
    if reach.tasks_folder:
        deny_write.append(reach.tasks_folder)
    network: dict[str, Any] = {
        "allowedDomains": allowed.domains,
        "strictAllowlist": True,
        "deniedDomains": [],
    }
    if allowed.unix_sockets:
        network["allowAllUnixSockets"] = True  # which turns the seccomp filter off
    settings: dict[str, Any] = {
        "network": network,
        "filesystem": {
            "denyRead": [
                *DENIED_READS,
                *(os.path.expanduser(path) for path in HOME_DIRECTORIES),
            ],
            "allowRead": [*allowed.read, *([package] if package else [])],
            "allowWrite": allowed.write,
            "denyWrite": deny_write,
        },
    }
    if allowed.nested_namespaces:
        # So that the Agent's own sandbox can run inside, which turns `srt`'s namespace filter off.
        settings["allowNestedUserNamespaces"] = True
    ripgrep = shutil.which("rg")  # which `srt` needs, and may not find in the cleaned PATH
    if ripgrep:
        settings["ripgrep"] = {"command": ripgrep}
    return settings


def _cache_variables(cache: str, caches: dict[str, str]) -> dict[str, str]:
    """The variables that point into a program's private cache: `XDG_CACHE_HOME`, npm's, and
    those of its Grants' `caches`. Copied in each adapter, as `FALLBACK_PATH` is.
    """
    return {
        "XDG_CACHE_HOME": cache,
        # npm keeps its cache in `~/.npm` and does not follow XDG.
        "npm_config_cache": os.path.join(cache, "npm"),
        **{name: os.path.join(cache, path) for name, path in caches.items()},
    }


def _environment(
    reach: Reach, temporary: str, command_minutes: float | None, caches: dict[str, str]
) -> dict[str, str]:
    """All a program inherits: no `TMUX`, no `ANTHROPIC_API_KEY`, no tokens, nothing that was in
    cdeck's own environment.
    """
    path = [os.path.expanduser(entry) for entry in FALLBACK_PATH]
    for granted in reach.read:
        path += [granted, os.path.join(granted, "bin")]
    environment = {
        "HOME": os.path.expanduser("~"),
        "USER": os.environ.get("USER", ""),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PATH": os.pathsep.join(path),
        "TMPDIR": temporary,
        "CLAUDE_CODE_TMPDIR": temporary,
        **_cache_variables(os.path.join(temporary, "cache"), caches),
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    }
    if command_minutes:
        milliseconds = str(int(float(command_minutes) * 60_000))
        environment["BASH_DEFAULT_TIMEOUT_MS"] = milliseconds
        environment["BASH_MAX_TIMEOUT_MS"] = milliseconds
    return {name: value for name, value in environment.items() if value}


def _left_behind(reach: Reach) -> list[str]:
    """The empty files that the backend leaves when it is killed hard."""
    locks = ("config.lock", "config.worktree.lock") if reach.git_directory else ()
    return [
        *(os.path.join(reach.directory, name) for name in PLACEHOLDERS),
        *(os.path.join(reach.git_directory, name) for name in locks),
    ]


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
