"""The supervisor of one Agent step's Attempt (ADR-0019, ADR-0015).

It runs as a program of its own, apart from cdeck, which starts it and may then stop or restart
without ending the step. It imports only the standard library, and knows nothing of any Agent: the
Agent's adapter, a module it loads by path, says what to run, how to read what it prints and how
to judge how it ended. Called as `supervisor.py ATTEMPT_DIRECTORY ADAPTER_PATH`, it reads
`request.json` in the directory and writes these beside it, which cdeck reads.

Before it starts anything, it moves itself into a systemd scope of its own (`step_scope.py`,
ADR-0083) with the request's `memory_limit` in bytes (null for none; a request without the key, as
an earlier cdeck's, gets the default), keeping its process id. All the step starts is in that
scope, so a step that runs out of memory is ended alone. Where no scope can be had, the step runs
as it would without; in an Attempt, a `note` event says so if the machine can normally limit
memory. Whenever the system killed a process of the scope for lack of memory, and the user did not
cancel, the outcome is `failed` for `out_of_memory`, with the message of `step_scope`. At every end
it kills whatever is still in the scope, in a session of its own or not.

The files:

- `status.json`: the process id, the start, the step's private temporary directory
  (`temporary_directory`), whether it takes Steering messages (`steering`), whether its time
  limit can be extended while it runs (`extending`, always true here), and the exit code once
  the Agent has ended. The directory is made, and written here, before the adapter's `build` runs,
  so that cdeck can remove it if this process is killed and never gets to. Also the `scope` and
  the `memory_limit` in force, each null where there is none. Both are written before the scope
  is entered, so that cdeck can close it if this process is killed; so is `scope` in
  `verify-status.json`.
- `raw.jsonl` and `stderr.txt`: what the Agent printed, as it printed it
- `events.jsonl`: cdeck's own vocabulary of the same, as the adapter's parser gives it
- `outcome.json`: how the Attempt ended, written last and only once
- `cancel`: written by cdeck, to end the Attempt early
- `steer-ID.json`: written by cdeck, `{"id", "text"}`, a Steering message for the Agent (ADR-0027).
  The supervisor writes the adapter's `message(text, id)` to the Agent's stdin and adds a
  `steering_sent` event; once the parser reports a `user_message` event with that `id` (the Agent
  has taken it into its conversation) it adds `steering_delivered`. A message it never wrote,
  as stdin was closed by then, or that the Agent ended without echoing, gets
  `steering_not_delivered` instead. All three hold `id` and `text`. Stdin is closed at the
  first `turn_result` that no written message still awaits its echo behind, or at once at a line
  the parser can't read, which may have been either: what awaited its echo then is Not delivered.
- `time-limit.json`: written by cdeck, `{"minutes": N}`, the step's new time limit in minutes,
  counted from its start (ADR-0044). The supervisor re-reads it as it runs and moves the deadline
  to the start plus N minutes, adding a `time_limit_extended` event with `minutes` (the new limit)
  and `minutes_added`. A limit no later than the one it has is ignored.

Called as `supervisor.py --verify ATTEMPT_DIRECTORY ADAPTER_PATH`, it instead runs the step's
Verify commands (ADR-0052), each in cdeck's Sandbox (`cdeck/sandbox`, which it loads by path,
ADR-0057), whatever the Agent. That gives `argv` to put before the command, `env` and
`cleanup_empty_files`. (A wrapped Agent's `env` is its adapter's, `build`'s.) It reads
`verify-request.json`: `directory`, `grants`, `task_files`, `commands` of `{run, dir}` and
`seconds`, the most they may take together. It writes `verify-status.json` and, last,
`verify-outcome.json`, which holds one of `commands` (each `run`, `dir`, `exit_code`,
`timed_out`, `output`), `unavailable` (why the sandbox could not start), `cancelled` (the
`cancel` file) or `stopped` (`verify-cancel`, which cdeck writes to start them again).

Formats only grow. A reader ignores the fields it doesn't know.

The adapter has three functions, and a fourth if the Agent takes messages while it runs:

- `build(request, attempt_directory, temporary) -> spec`: `temporary` is the step's private
  temporary directory, which the supervisor made (short, and for the step alone: mode 0700) and
  removes itself, on every path out and before `outcome.json` is written. The spec is a dict with
  `argv`, `env`, `cwd`, `stdin` (text, or None), `close_stdin_on` (the `kind` of the event that
  closes stdin once the parser reports it, or None to close it right after `stdin` is written),
  `poll_seconds` (optional, how often to call
  the adapter's `poll`), `gentle_signal` (a signal's name),
  `gentle_seconds` and `term_seconds` (how long each of the first two stages of ending the step
  waits), `cleanup_empty_files` (paths of empty files the Agent may leave behind, to be removed
  if they are still empty).
- `needs(request, attempt_directory, temporary) -> dict | None`, optional: what the Agent's own
  process needs, which no Grant can name, for an adapter whose Agent runs whole in cdeck's
  Sandbox (ADR-0057). Its keys, all optional: `read` (paths: the Agent's program and what it
  reads), `write` (paths: its login and state), `domains` (its API), `unix_sockets` (true if its
  own sandbox listens on a socket), `node` (true if it is a script of Node, which the Sandbox then
  finds and lets it read) and `env` (set on the program after the Sandbox, which
  overwrites `TMPDIR`). The supervisor puts the Sandbox, with the step's reach and these needs,
  before `build`'s argv. They go to this process alone, never a Verify command. None, or an
  adapter without it, runs the spec as it is (a Model step, ADR-0028). A Sandbox that can't start
  fails the step as `sandbox_unavailable`, also one that ends before the Agent in it starts.
- `TAKES_MCP_SERVERS`, optional: true for an adapter that starts the request's `mcp_servers`
  (ADR-0058). The supervisor then wraps each server's command in the Sandbox with its own Grants
  and puts the result in the server's `wrapped` (`argv`, and `env` for whoever starts it) before
  `build`, and adds the servers' reach to the Agent's `needs`. A server that can't be wrapped fails
  the step as `mcp_unavailable`, naming it, before the Agent starts.
- `MCP_UNSUPPORTED`, optional: for an adapter without `TAKES_MCP_SERVERS`, the reason it can't
  start servers. A step that names any then fails as `mcp_unavailable` with that reason, naming
  them, before the Agent starts. Without it, the generic reason names the Agent (its adapter's
  directory): a step that names servers is never run with them ignored.
- `parse(line, request) -> events`: a list of dicts, each with a `kind`. One with `stop` set ends
  the step at once, as `stopped` unless it names another reason in `ended_by`, which `judge` is
  then given.
- `poll(request) -> events`, optional: called every `poll_seconds` while the step runs, for what
  the Agent's output doesn't show, such as a count kept in a file. Its events are as `parse`'s.
- `message(text, message_id) -> str`: what to write to the Agent's stdin for a Steering message,
  which the Agent's output echoes as a `user_message` event holding `message_id`. An adapter
  without it says in `status.json` that the supervisor takes no Steering messages.
- `judge(lines, exit_code, ended_by, stderr, request) -> outcome`: a dict. `ended_by` is None, or
  `time_limit`, `cancelled` or `stopped`.
"""

import contextlib
import glob
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from types import ModuleType
from typing import Any, cast

FORMAT = 1
TEMPORARY_PREFIX = "cdeck-step-"  # what names a step's temporary directory, which cdeck may remove
OTHER_TASKS_FILE = "other-tasks.json"  # in the Attempt's directory: the folder's files, by name
CHECK_SECONDS = 0.05  # how often the supervisor looks whether the step is to be ended
DEFAULT_GENTLE_SECONDS = 30.0
DEFAULT_TERM_SECONDS = 10.0
VERIFY_TERM_SECONDS = 2.0  # what a Verify command has between SIGTERM and SIGKILL
PROBE_SECONDS = 60.0  # the most it may take to find that the sandbox starts
OUTPUT_BYTES = 64 * 1024  # of the end of a Verify command's output that is kept
OUTPUT_LINES = 200


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _write_json(path: str, content: dict[str, Any]) -> None:
    """Write the file whole or not at all, so that a reader never finds half of it."""
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(content, file)
    os.replace(temporary, path)


def _load_sandbox() -> ModuleType:
    """cdeck's sandbox module, loaded by path as the supervisor runs outside cdeck's package."""
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "sandbox", "__init__.py")
    return _load(path, "cdeck_sandbox")


def _load(path: str, name: str = "cdeck_step_adapter") -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_step_scope() -> ModuleType:
    """cdeck's module of the scopes, loaded by path as the sandbox module is."""
    return _load(os.path.join(os.path.dirname(__file__), "step_scope.py"), "cdeck_step_scope")


def _wanted_limit(request_path: str, default: int) -> int | None:
    """The memory limit the request asks for, in bytes, None for none. A request that can't be
    read is reported by whoever reads it next.
    """
    try:
        with open(request_path, encoding="utf-8") as file:
            limit = json.load(file).get("memory_limit", default)
    except Exception:
        return default
    return limit if limit is None or type(limit) is int else default


def _enter_scope(
    step_scope: ModuleType, request_path: str, status_path: str, status: dict[str, Any]
) -> tuple[Any, int | None]:
    """Write the first status and move into a scope of its own. The scope, None if that can't be
    done, and the limit that was wanted. A scope that may exist all the same stays named in the
    status, marked `scope_unsure`, for cdeck to close.
    """
    wanted = _wanted_limit(request_path, step_scope.DEFAULT_LIMIT)
    name = step_scope.new_name()
    status["scope"], status["memory_limit"] = name, wanted
    _write_json(status_path, status)  # before the scope is entered, so that cdeck can close it
    scope, unsure = step_scope.enter(name, wanted)
    if unsure:
        status["scope_unsure"] = True
    elif scope is None:
        status["scope"] = None
    if scope is not None:
        _survive_out_of_memory(scope)
    limit = None if scope is None else scope.limit
    if scope is None or limit != wanted:
        status["memory_limit"] = limit
        _write_json(status_path, status)
    return scope, wanted


def _survive_out_of_memory(scope: Any) -> None:
    """After a kill for lack of memory, systemd sends SIGTERM to all that is left in the scope,
    this process too, which is to live and say what happened. Any other SIGTERM, as at a reboot,
    ends it.
    """

    def handle(number: int, frame: object) -> None:
        if scope.ran_out() is None:
            signal.signal(number, signal.SIG_DFL)
            os.kill(os.getpid(), number)

    signal.signal(signal.SIGTERM, handle)


def _for_work(scope: Any) -> contextlib.AbstractContextManager[None]:
    """What is started within this is held to the scope's memory limit."""
    return contextlib.nullcontext() if scope is None else scope.for_work()


def _end_others(scope: Any) -> None:
    if scope is not None:
        scope.end_others()


def _for_memory(
    outcome: dict[str, Any],
    scope: Any,
    cancelled: bool,
    failed: Callable[[str], dict[str, Any]],
) -> dict[str, Any]:
    """The outcome to write, given whether the scope ran out of memory. If it did, that is marked
    as `ran_out_of_memory`, on which cdeck closes the scope, and the step failed for it, as
    `failed` makes of the message, whatever it seemed to end of, unless the user cancelled it.
    """
    message = None if scope is None else scope.ran_out()
    if message is None:
        return outcome
    return {**(outcome if cancelled else failed(message)), "ran_out_of_memory": True}


def _write_outcome(path: str, outcome: dict[str, Any], scope: Any) -> None:
    """Write how the Attempt ended. Called once the step's processes have ended, as the Agent may
    exit before a kill for lack of memory is seen.
    """

    def failed(message: str) -> dict[str, Any]:
        memory = {"result": "failed", "reason": "out_of_memory", "message": message, "reset": None}
        return {**outcome, **memory}

    _write_json(path, _for_memory(outcome, scope, outcome.get("result") == "cancelled", failed))


def _sandbox(
    request: dict[str, Any], home: str, temporary: str, needs: dict[str, Any] | None = None
) -> dict[str, Any]:
    """What to put before a program: the Sandbox's. A Verify command's has no `needs`; an Agent's
    process has its Agent's, which the adapter declared.
    """
    sandbox = _load_sandbox()
    declared = None if needs is None else sandbox.needs_of(needs)
    grants = request.get("grants") or {}
    return sandbox.wrap(
        sandbox.reach_of(request),
        home,
        temporary,
        declared,
        grants.get("command_minutes"),
        grants.get("caches"),
    )


def _make_caches(temporary: str, request: dict[str, Any]) -> None:
    """The directories in the private cache that the program's variables name, npm's and those of
    its Grants' `caches`, so that they exist before it starts.
    """
    caches = (request.get("grants") or {}).get("caches") or {}
    for path in ("npm", *caches.values()):
        os.makedirs(os.path.join(temporary, "cache", path), mode=0o700, exist_ok=True)


class McpUnavailable(Exception):
    """A step's MCP server could not be wrapped by the Sandbox: the step ends as
    `mcp_unavailable`, the message naming the server (ADR-0058).
    """


def _with_wrapped_servers(
    adapter: ModuleType, request: dict[str, Any], directory: str, temporary: str
) -> dict[str, Any]:
    """The request with each MCP server's command wrapped by the Sandbox, under `wrapped`, for an
    adapter that starts them (`TAKES_MCP_SERVERS`): the builder writes it into the Agent's
    configuration. In memory only: `request.json` is not rewritten.
    """
    servers = request.get("mcp_servers")
    if not servers:
        return request
    if not getattr(adapter, "TAKES_MCP_SERVERS", False):
        # Never ignored: the step would run without servers its file says it needs.
        names = ", ".join(repr(server.get("name")) for server in servers)
        agent = os.path.basename(os.path.dirname(getattr(adapter, "__file__", "") or "")) or "Agent"
        why = getattr(adapter, "MCP_UNSUPPORTED", None) or f"the {agent} Agent cannot start them"
        raise McpUnavailable(f"The MCP server {names} cannot be used: {why}.")
    sandbox = _load_sandbox()
    caches = (request.get("grants") or {}).get("caches") or {}
    wrapped = []
    for index, server in enumerate(servers):
        scratch = os.path.join(temporary, f"server-{index}")
        os.makedirs(scratch, mode=0o700, exist_ok=True)
        try:
            wrapped_server = sandbox.wrap_server(server, request["directory"], scratch, caches)
        except Exception as error:
            raise McpUnavailable(
                f"The MCP server {server.get('name')!r} could not be wrapped by the Sandbox: "
                f"{error}"
            ) from error
        wrapped.append({**server, "wrapped": wrapped_server})
    return {**request, "mcp_servers": wrapped}


def _with_tasks_folder(request: dict[str, Any], directory: str, temporary: str) -> dict[str, Any]:
    """The request with the folder of the Project's other Tasks made (ADR-0089), if it asks for
    one: its path under `tasks_folder`, which the adapter and the Sandbox keep read-only, and in the
    prompt where the placeholder stood. In memory only: `request.json` is not rewritten. It goes
    with the temporary directory.
    """
    wanted = request.get("other_tasks")
    if not wanted:
        return request
    folder = os.path.join(temporary, "tasks")
    os.mkdir(folder, 0o700)
    kept = os.path.join(directory, OTHER_TASKS_FILE)
    with open(kept, encoding="utf-8") as file:
        files = json.load(file)
    for name, text in files.items():
        with open(os.path.join(folder, name), "w", encoding="utf-8") as file:
            file.write(text)
    os.remove(kept)
    prompt = request["prompt"].replace(wanted["placeholder"], folder)
    return {**request, "prompt": prompt, "tasks_folder": folder}


def _wrapped(
    adapter: ModuleType,
    request: dict[str, Any],
    spec: dict[str, Any],
    directory: str,
    temporary: str,
) -> dict[str, Any]:
    """The adapter's spec with its command run in the Sandbox, if the adapter declares its Agent's
    `needs`, as a spec's own would not. Whatever goes wrong, nothing is run outside it. The
    environment stays the adapter's, whole: the Sandbox gives none for an Agent's process.
    """
    needs = getattr(adapter, "needs", None)
    declared = needs(request, directory, temporary) if callable(needs) else None
    if declared is None:
        return spec
    if request.get("mcp_servers"):
        declared = _load_sandbox().with_servers(declared, request["mcp_servers"])
    home = os.path.join(directory, "sandbox-home")
    os.makedirs(home, mode=0o700, exist_ok=True)
    wrapping = _sandbox(request, home, temporary, declared)
    return {
        **spec,
        "argv": [*wrapping["argv"], *spec["argv"]],
        "cleanup_empty_files": [
            *spec.get("cleanup_empty_files", []),
            *wrapping["cleanup_empty_files"],
        ],
        "started_file": wrapping["started_file"],
    }


def _never_started(spec: dict[str, Any], lines: list[str]) -> bool:
    """Whether the Sandbox ended before the Agent in it began: it notes its start in a file. What
    the Agent printed counts as a start too, as its commands could remove the file.
    """
    started = spec.get("started_file")
    return started is not None and not lines and not os.path.exists(started)


def _signal_group(process: subprocess.Popen, number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, number)


def _end(process: subprocess.Popen, spec: dict[str, Any]) -> None:
    """End the Agent and all it started, in stages: the Agent's own gentle signal, which lets it
    report what it cost, then SIGTERM, then SIGKILL.
    """
    stages = (
        (getattr(signal, spec.get("gentle_signal", "SIGINT")), spec.get("gentle_seconds")),
        (signal.SIGTERM, spec.get("term_seconds")),
    )
    defaults = (DEFAULT_GENTLE_SECONDS, DEFAULT_TERM_SECONDS)
    for (number, seconds), default in zip(stages, defaults, strict=True):
        _signal_group(process, number)
        try:
            process.wait(default if seconds is None else seconds)
            return
        except subprocess.TimeoutExpired:
            continue
    _signal_group(process, signal.SIGKILL)
    process.wait()


def _clean_up(spec: dict[str, Any]) -> None:
    """Remove what a step ended hard leaves behind: lock files and empty placeholder files."""
    for path in spec.get("cleanup_empty_files", []):
        with contextlib.suppress(OSError):
            if os.path.isfile(path) and os.path.getsize(path) == 0:
                os.remove(path)


def _read_lines(path: str) -> list[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read().splitlines()
    except OSError:
        return []


def _failed(message: str, reason: str = "error_result") -> dict[str, Any]:
    return {
        "format": FORMAT,
        "result": "failed",
        "reason": reason,
        "reset": None,
        "message": message,
        "facts": {},
    }


def run(directory: str, adapter_path: str) -> None:
    """Carry out the Attempt in this directory, from its request to its outcome."""

    def path(name: str) -> str:
        return os.path.join(directory, name)

    status: dict[str, Any] = {
        "format": FORMAT,
        "pid": os.getpid(),
        "started_at": _now(),
        "exit_code": None,
    }
    step_scope = _load_step_scope()
    scope, wanted = _enter_scope(step_scope, path("request.json"), path("status.json"), status)
    if wanted is not None and status["memory_limit"] is None and step_scope.problem() is None:
        # Where the machine never can, the Settings page says so, and a note in every step would
        # be noise.
        note = {"at": _now(), "kind": "note", "text": "This step has no memory limit."}
        with open(path("events.jsonl"), "a", encoding="utf-8") as events:
            events.write(json.dumps(note) + "\n")
    temporary: str | None = None

    def give_up(outcome: dict[str, Any]) -> None:
        """End a step that never got to run its Agent."""
        _end_others(scope)
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)
        _write_outcome(path("outcome.json"), outcome, scope)

    try:
        # Short, as a socket's path has a low length limit, and private: commands may not read
        # /tmp. Recorded at once, so that cdeck can remove it if this process is killed.
        temporary = tempfile.mkdtemp(prefix=TEMPORARY_PREFIX)
        os.chmod(temporary, 0o700)
        os.mkdir(os.path.join(temporary, "cache"), 0o700)  # the program's XDG_CACHE_HOME
        status["temporary_directory"] = temporary
        _write_json(path("status.json"), status)
        with open(path("request.json"), encoding="utf-8") as file:
            request = json.load(file)
        _make_caches(temporary, request)
        request = _with_tasks_folder(request, directory, temporary)
        adapter = _load(adapter_path)
        try:
            request = _with_wrapped_servers(adapter, request, directory, temporary)
        except Exception as error:  # a server never runs uncontained (ADR-0058)
            give_up(_failed(str(error), "mcp_unavailable"))
            return
        spec = adapter.build(request, directory, temporary)
        try:
            spec = _wrapped(adapter, request, spec, directory, temporary)
        except Exception as error:  # the Agent never runs uncontained (ADR-0057)
            give_up(_failed(str(error), "sandbox_unavailable"))
            return
        # Said once the adapter is known, so that cdeck knows whether a message could go in.
        status["steering"] = callable(getattr(adapter, "message", None))
        status["extending"] = True
        _write_json(path("status.json"), status)
    except Exception as error:  # whatever it was, the step ends with a reason
        give_up(_failed(f"The step could not be set up: {error}"))
        return
    try:
        outcome = _carry_out(directory, adapter, request, spec, status, scope)
    finally:
        _end_others(scope)
        shutil.rmtree(temporary, ignore_errors=True)
    _write_outcome(path("outcome.json"), outcome, scope)


def _carry_out(
    directory: str,
    adapter: ModuleType,
    request: dict[str, Any],
    spec: dict[str, Any],
    status: dict[str, Any],
    scope: Any,
) -> dict[str, Any]:
    """Run the Agent as the adapter's spec says, to its end, and return the outcome."""

    def path(name: str) -> str:
        return os.path.join(directory, name)

    takes_messages = status["steering"]
    stop = threading.Event()
    stop_reason = ["stopped"]  # what `judge` is told ended the step, if an event ended it
    with (
        open(path("raw.jsonl"), "a", encoding="utf-8") as raw,
        open(path("events.jsonl"), "a", encoding="utf-8") as events,
        open(path("stderr.txt"), "ab") as stderr,
    ):
        try:
            with _for_work(scope):
                process = subprocess.Popen(
                    spec["argv"],
                    cwd=spec["cwd"],
                    env=spec["env"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=stderr,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    # A group of its own, to end it and all it starts, and a signal meant for cdeck
                    # is not to reach it.
                    start_new_session=True,
                )
        except OSError as error:
            _end_others(scope)
            _clean_up(spec)
            return _failed(f"The Agent could not be run: {error}")

        close_on = spec.get("close_stdin_on")
        lock = threading.Lock()  # for `events` and `waiting`, never held while stdin is written
        stdin_lock = threading.Lock()  # for writing and closing stdin
        # Steering messages written to the Agent and not yet echoed by it, by id, with their text.
        waiting: dict[str, str] = {}
        stdin_closed = False
        assert process.stdin is not None and process.stdout is not None
        stdin, stdout = process.stdin, process.stdout
        fed = threading.Event()  # the prompt is written: a message may follow

        def record(event: dict[str, Any]) -> None:
            with lock:
                events.write(json.dumps({"at": _now(), **event}) + "\n")
                events.flush()

        def close_stdin(only_if_idle: bool = False) -> None:
            """Close stdin, for good. With `only_if_idle`, only if no written Steering message
            still awaits its echo: checked under the lock that a message is written under, so that
            one is either written before stdin closes or found closed.
            """
            nonlocal stdin_closed
            with stdin_lock:
                with lock:
                    if only_if_idle and waiting:
                        return
                stdin_closed = True
                with contextlib.suppress(OSError):
                    stdin.close()

        def feed() -> None:
            with stdin_lock, contextlib.suppress(OSError):
                if spec.get("stdin"):
                    stdin.write(spec["stdin"])
                    stdin.flush()
            fed.set()
            if not close_on:
                close_stdin()

        handled: set[str] = set()

        def not_delivered(message_id: str, text: str) -> None:
            record({"kind": "steering_not_delivered", "id": message_id, "text": text})

        def send_steering(final: bool = False) -> None:
            """Write each Steering message cdeck left in the directory, oldest first, to the
            Agent, once the prompt is in and while stdin is open. One found when stdin is closed
            (or, with `final`, when the Agent has ended) was never written: it is Not delivered.
            """
            if not takes_messages or not (final or fed.is_set()):
                return
            names = glob.glob(os.path.join(glob.escape(directory), "steer-*.json"))

            def age(name: str) -> tuple[int, str]:
                try:
                    return os.stat(name).st_mtime_ns, name
                except OSError:  # gone since the glob
                    return -1, name

            for name in sorted(names, key=age):
                if name in handled:
                    continue
                handled.add(name)
                try:
                    with open(name, encoding="utf-8") as file:
                        message = json.load(file)
                    message_id, text = str(message["id"]), str(message["text"])
                    line = adapter.message(text, message_id)
                except Exception:  # a message that can't be read goes unsent
                    continue
                with stdin_lock:
                    if stdin_closed or final:
                        written = False
                    else:
                        with lock:
                            waiting[message_id] = text
                        # Recorded before it is written, so that its echo never comes ahead of it.
                        record({"kind": "steering_sent", "id": message_id, "text": text})
                        try:
                            stdin.write(line)
                            stdin.flush()
                            written = True
                        except (OSError, ValueError):
                            with lock:
                                waiting.pop(message_id, None)
                            written = False
                if not written:
                    not_delivered(message_id, text)

        def read() -> None:
            for line in stdout:
                raw.write(line if line.endswith("\n") else line + "\n")
                raw.flush()
                try:
                    found = adapter.parse(line, request)
                except Exception as error:  # one line must not end the step
                    found = [{"kind": "note", "text": f"A line could not be read: {error}"}]
                    # What the line held is lost, maybe the end of a turn or the echo of a
                    # message, so waiting for either could hang the step: end the input now.
                    close_stdin()
                    with lock:
                        unheard = list(waiting.items())
                        waiting.clear()
                    for message_id, text in unheard:
                        not_delivered(message_id, text)
                for event in found:
                    record(event)
                    if event.get("stop"):
                        if not stop.is_set():
                            stop_reason[0] = str(event.get("ended_by") or "stopped")
                        stop.set()
                    # The echo of a Steering message is what makes it Delivered.
                    if event.get("kind") == "user_message":
                        with lock:
                            text = waiting.pop(str(event.get("id")), None)
                        if text is not None:
                            record({"kind": "steering_delivered", "id": event["id"], "text": text})
                    # Stdin stays open while a message is yet to be echoed, which starts a turn.
                    if close_on and event.get("kind") == close_on:
                        close_stdin(only_if_idle=True)

        threads = [threading.Thread(target=feed, daemon=True), threading.Thread(target=read)]
        for thread in threads:
            thread.start()
        minutes = (request.get("limits") or {}).get("minutes")
        started = time.monotonic()
        deadline = started + minutes * 60 if minutes else None
        limit_seen: list[int | None] = [None]  # the time-limit.json last read, by its mtime

        def extend() -> None:
            """Move the deadline to what cdeck last wrote to `time-limit.json`, if it is later."""
            nonlocal minutes, deadline
            try:
                changed = os.stat(path("time-limit.json")).st_mtime_ns
            except OSError:
                return
            if changed == limit_seen[0]:
                return
            limit_seen[0] = changed
            try:
                with open(path("time-limit.json"), encoding="utf-8") as file:
                    wanted = json.load(file)["minutes"]
            except (OSError, ValueError, KeyError, TypeError):
                return
            if not isinstance(wanted, int | float) or isinstance(wanted, bool):
                return
            if deadline is None or not minutes or wanted <= minutes:
                return
            added = wanted - minutes
            record({"kind": "time_limit_extended", "minutes": wanted, "minutes_added": added})
            minutes = wanted
            deadline = started + wanted * 60

        ended_by = None
        poll = getattr(adapter, "poll", None)
        poll_every = float(spec.get("poll_seconds") or 1.0)
        next_poll = time.monotonic()
        while process.poll() is None:
            if callable(poll) and time.monotonic() >= next_poll:
                next_poll = time.monotonic() + poll_every
                try:
                    found = poll(request)
                except Exception as error:  # a failed look must not end the step
                    found = [{"kind": "note", "text": f"The step could not be watched: {error}"}]
                    poll = None
                for event in found:
                    record(event)
                    if event.get("stop"):
                        if not stop.is_set():
                            stop_reason[0] = str(event.get("ended_by") or "stopped")
                        stop.set()
            extend()
            if deadline is not None and time.monotonic() >= deadline:
                ended_by = "time_limit"
            elif os.path.exists(path("cancel")):
                ended_by = "cancelled"
            elif scope is not None and scope.ran_out() is not None:
                ended_by = "stopped"
            elif stop.is_set():
                ended_by = stop_reason[0]
            if ended_by:
                _end(process, spec)
                break
            send_steering()
            time.sleep(CHECK_SECONDS)
        # Whatever the step started and left running ends with it.
        _signal_group(process, signal.SIGKILL)
        _end_others(scope)  # those in a session of their own too
        threads[1].join(timeout=5)
        # What never went in, or went in and was never taken, is Not delivered.
        send_steering(final=True)
        with lock:
            unheard = list(waiting.items())
            waiting.clear()
        for message_id, text in unheard:
            not_delivered(message_id, text)

    exit_code = process.returncode
    _clean_up(spec)
    lines = _read_lines(path("raw.jsonl"))
    try:
        outcome = adapter.judge(
            lines,
            exit_code,
            ended_by,
            "\n".join(_read_lines(path("stderr.txt"))),
            request,
        )
    except Exception as error:
        outcome = _failed(f"The outcome could not be judged: {error}")
    if outcome.get("reason") == "error_result" and _never_started(spec, lines):
        outcome = {**outcome, "reason": "sandbox_unavailable"}
    status["exit_code"] = exit_code
    status["ended_at"] = _now()
    _write_json(path("status.json"), status)
    return outcome


class _Stopped(Exception):
    """A file asked for the Verify commands to end. `key` is what the outcome then says."""

    def __init__(self, key: str) -> None:
        self.key = key


def _stop_asked(directory: str, scope: Any) -> None:
    for name, key in (("cancel", "cancelled"), ("verify-cancel", "stopped")):
        if os.path.exists(os.path.join(directory, name)):
            raise _Stopped(key)
    if scope is not None and scope.ran_out() is not None:
        raise _Stopped("out_of_memory")


def _sandboxed(
    directory: str, argv: list[str], cwd: str, env: dict[str, str], deadline: float, scope: Any
) -> tuple[int | None, bool, str]:
    """Run one command to its end or the deadline: its exit code (None if it was stopped or
    could not be run), whether it timed out, and the end of what it printed.
    """
    try:
        with _for_work(scope):
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except OSError as error:
        return None, False, f"It could not be run: {error}"
    kept = bytearray()
    pipe = cast("io.BufferedReader", process.stdout)  # a pipe of bytes, with `read1`

    def read() -> None:
        while chunk := pipe.read1(8192):
            kept.extend(chunk)
            del kept[:-OUTPUT_BYTES]

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    timed_out = False
    try:
        while process.poll() is None:
            _stop_asked(directory, scope)
            if time.monotonic() >= deadline:
                timed_out = True
                break
            time.sleep(CHECK_SECONDS)
    finally:
        if process.poll() is None:
            _signal_group(process, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(VERIFY_TERM_SECONDS)
        _signal_group(process, signal.SIGKILL)  # and whatever it left running
        process.wait()
        reader.join(timeout=5)
    lines = bytes(kept).decode("utf-8", errors="replace").splitlines()
    output = "\n".join(lines[-OUTPUT_LINES:])
    return (None if timed_out else process.returncode), timed_out, output


def _verify_commands(
    directory: str, request: dict[str, Any], spec: dict[str, Any], scope: Any
) -> dict[str, Any]:
    worktree = request["directory"]
    probe = time.monotonic() + PROBE_SECONDS
    code, timed_out, output = _sandboxed(
        directory, [*spec["argv"], "sh", "-c", ":"], worktree, spec["env"], probe, scope
    )
    if code != 0:
        why = "It did not start in time." if timed_out else output.strip()[-500:]
        return {"unavailable": why}
    deadline = time.monotonic() + request["seconds"]
    results = []
    for command in request["commands"]:
        _stop_asked(directory, scope)
        result = {**command, "exit_code": None, "timed_out": False, "output": ""}
        results.append(result)
        where = os.path.join(worktree, command["dir"])
        if time.monotonic() >= deadline:
            result["timed_out"] = True
        elif not os.path.isdir(where):
            result["output"] = f"directory not found: {command['dir']}"
        else:
            argv = [*spec["argv"], "sh", "-c", 'cd -- "$1" && exec sh -c "$2"', "sh"]
            code, timed_out, output = _sandboxed(
                directory, [*argv, where, command["run"]], worktree, spec["env"], deadline, scope
            )
            result.update(exit_code=code, timed_out=timed_out, output=output)
    return {"commands": results}


def verify(directory: str, adapter_path: str) -> None:
    """Run the Verify commands of the Attempt in this directory, and write what came of them."""

    def path(name: str) -> str:
        return os.path.join(directory, name)

    status: dict[str, Any] = {"format": FORMAT, "pid": os.getpid(), "started_at": _now()}
    scope, _ = _enter_scope(
        _load_step_scope(), path("verify-request.json"), path("verify-status.json"), status
    )
    temporary: str | None = None
    spec: dict[str, Any] = {}
    try:
        temporary = tempfile.mkdtemp(prefix=TEMPORARY_PREFIX)
        os.chmod(temporary, 0o700)
        os.mkdir(os.path.join(temporary, "cache"), 0o700)  # the program's XDG_CACHE_HOME
        status["temporary_directory"] = temporary
        _write_json(path("verify-status.json"), status)
        with open(path("verify-request.json"), encoding="utf-8") as file:
            request = json.load(file)
        _make_caches(temporary, request)
        home = path("verify-home")
        os.makedirs(home, mode=0o700, exist_ok=True)
        spec = _sandbox(request, home, temporary)
        outcome = _verify_commands(directory, request, spec, scope)
    except _Stopped as stopped:
        outcome = {stopped.key: True}
    except Exception as error:  # whatever it was, nothing is run outside the sandbox
        outcome = {"unavailable": str(error)}
    finally:
        _end_others(scope)
        _clean_up(spec)
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)
    _write_verify_outcome(path("verify-outcome.json"), outcome, scope)


def _write_verify_outcome(path: str, outcome: dict[str, Any], scope: Any) -> None:
    """As `_write_outcome`, for the commands' outcome: `out_of_memory` holds the message."""
    outcome = _for_memory(
        outcome,
        scope,
        bool(outcome.get("cancelled")),
        lambda message: {"out_of_memory": message},
    )
    _write_json(path, {"format": FORMAT, **outcome})


if __name__ == "__main__":
    if sys.argv[1] == "--verify":
        verify(sys.argv[2], sys.argv[3])
    else:
        run(sys.argv[1], sys.argv[2])
