"""The systemd scope a step runs in, with its memory limit (ADR-0083).

A scope is a cgroup of its own, so that a step that runs out of memory is ended alone: neither
cdeck nor another step is in it. The supervisor moves itself into one as it starts, before it starts
anything else, and keeps its process id. Within the scope, what it then starts is in a group apart
(`work`) that has the limit, so that the supervisor is not killed along with it and can say what
happened. cdeck closes the scope of a supervisor that was killed all the same, and learns from it
whether memory was the cause.

Only the standard library may be imported here, as the supervisor loads this file by path. Nothing
here raises: where systemd's user manager can't be used, a step runs without a scope.
"""

import contextlib
import os
import signal
import subprocess
import time
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import NamedTuple

GIGABYTE = 1024**3
DEFAULT_LIMIT = 8 * GIGABYTE
CALL_SECONDS = 10.0  # the most a call of systemd may take
MOVE_SECONDS = 5.0  # the most systemd may take to move the supervisor, once asked
END_SECONDS = 5.0  # how long the processes left in a scope are killed for
HEADROOM = GIGABYTE // 4  # what the whole scope may use past the limit: the supervisor's own

_CGROUPS = Path("/sys/fs/cgroup")
_MANAGER = (
    "org.freedesktop.systemd1",
    "/org/freedesktop/systemd1",
    "org.freedesktop.systemd1.Manager",
)
_WHERE = "The limit is in Settings, under Memory per step."


class Reply(NamedTuple):
    """How a call ended. All defaults: the program could not be run."""

    printed: str | None = None  # what it printed, if it succeeded
    refused: bool = False  # it ran, and said no
    timed_out: bool = False  # no answer in time, so what was asked may yet be done


class Closing(NamedTuple):
    """What came of closing a scope. `done`: systemd answered, and it is gone or reset; if not,
    try again. `answered` is False where systemd could not be asked. `message` is what to tell the
    user if the scope had run out of memory.
    """

    done: bool
    answered: bool = True
    message: str | None = None


class Scope(NamedTuple):
    """The scope this process is in. `limit` is in bytes, None where none is in force."""

    name: str
    cgroup: Path
    limit: int | None
    grouped: bool = False  # whether `work` and the supervisor are groups of their own

    @contextlib.contextmanager
    def for_work(self) -> Generator[None]:
        """What is started within this, and all it starts, is held to the limit. This process is
        in the group only meanwhile, as a process begins in the group of the one that starts it.
        """
        if self.grouped:
            _move_to(self.cgroup / "work")
        try:
            yield
        finally:
            if self.grouped:
                _move_to(self.cgroup / "supervisor")

    def ran_out(self) -> str | None:
        """What to tell the user if the system killed a process of the scope for lack of memory,
        else None.
        """
        kills, at_limit = _events(self.cgroup)
        return _message(self.limit if at_limit else None) if kills else None

    def end_others(self) -> None:
        """Kill every process of the scope but this one, those in a session of their own too."""
        deadline = time.monotonic() + END_SECONDS
        while others := [pid for pid in _processes(self.cgroup) if pid != os.getpid()]:
            for pid in others:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
            if time.monotonic() >= deadline:
                return
            time.sleep(0.01)


def new_name() -> str:
    return f"cdeck-step-{uuid.uuid4().hex}.scope"


def enter(name: str, limit: int | None) -> tuple[Scope | None, bool]:
    """Move this process into a new scope of this name, with the memory limit in bytes, if any.
    None if that can't be done, and the process then stays where it was; the flag then says
    whether the scope may exist all the same, for cdeck to close.
    """
    properties = [
        ["PIDs", "au", "1", str(os.getpid())],
        ["Description", "s", "A step of cdeck"],
        ["Delegate", "b", "true"],  # the groups within it are this module's
    ]
    if limit is not None:
        # Without swap of its own, or a step could go on far past the limit by filling that.
        properties += [["MemoryMax", "t", str(limit + HEADROOM)], ["MemorySwapMax", "t", "0"]]
    # `stop` has systemd end the scope's other processes after a kill, and keep why until asked.
    # A systemd before 253 knows no such property of a scope, and refuses it. Only a refusal is
    # tried again without: after any other failure the unit may exist.
    for policy in ([["OOMPolicy", "s", "stop"]], []):
        wanted = properties + policy
        reply = _call(
            ["busctl", "--user", "call", *_MANAGER, "StartTransientUnit", "ssa(sv)a(sa(sv))"]
            + [name, "fail", str(len(wanted)), *(word for p in wanted for word in p), "0"]
        )
        if not reply.refused:
            break
    if reply.printed is None and not reply.timed_out:
        return None, False  # nothing was made, so nothing is waited for
    cgroup = _moved_to(name)
    if cgroup is None:
        # So that it can't be moved later. A stop would end this process if it had been moved, so
        # look right before.
        stopped = True
        if (cgroup := _in_scope(name)) is None:
            stopped = _systemctl("stop", name) is not None
            cgroup = _in_scope(name)
        if cgroup is None:
            return None, not stopped
    limited = limit is not None and _is_limited(cgroup)
    grouped = limited and _divide(cgroup, limit)
    return Scope(name, cgroup, limit if limited else None, grouped), False


def close(name: str, limit: int | None) -> Closing:
    """End all that is left in a scope whose supervisor has gone, and have systemd forget it."""
    found = _properties(name)
    if not found:
        return Closing(False, answered=False)
    if found.get("LoadState") != "loaded":
        return Closing(True)
    kills, at_limit = 0, False
    if group := found.get("ControlGroup"):  # not yet empty, so systemd may not have noticed a kill
        kills, at_limit = _events(_CGROUPS / group.lstrip("/"))
    _systemctl("kill", "--signal=SIGKILL", name)
    _systemctl("stop", name)
    stopped = _properties(name)
    if not stopped:
        return Closing(False, answered=False)  # not reset, which would forget why it ended
    if stopped.get("LoadState") == "loaded":
        found = stopped
    _systemctl("reset-failed", name)
    left = _properties(name)
    if not left:
        return Closing(False, answered=False)
    if left.get("LoadState") == "loaded" and left.get("ActiveState") != "inactive":
        return Closing(False)
    if not kills and found.get("Result") != "oom-kill":
        return Closing(True)
    peak = found.get("MemoryPeak", "")
    at_limit = at_limit or (limit is not None and peak.isdigit() and limit <= int(peak) < 2**64 - 1)
    return Closing(True, message=_message(limit if at_limit else None))


def problem() -> str | None:
    """Why no memory limit can be put on the steps here, in words for the user; None if one can."""
    shown = _systemctl("show", "--property=ControlGroup")
    group = (shown or "").strip().removeprefix("ControlGroup=")
    if not group:
        return "cdeck can’t reach systemd’s user manager here."
    try:
        controllers = (_CGROUPS / group.lstrip("/") / "cgroup.controllers").read_text().split()
    except OSError:
        controllers = []
    if "memory" not in controllers:
        return "systemd’s user manager can’t limit memory here."
    return None


def _divide(cgroup: Path, limit: int | None) -> bool:
    """Make the two groups of a limited scope, and move this process into its own. Whether that
    went well: if not, the limit of the whole scope, a little higher, is the one that holds.
    """
    try:
        (cgroup / "supervisor").mkdir()
        (cgroup / "work").mkdir()
        # First, as a group that has controllers for those below it can hold no process itself.
        (cgroup / "supervisor" / "cgroup.procs").write_text(str(os.getpid()))
        (cgroup / "cgroup.subtree_control").write_text("+memory")
        (cgroup / "work" / "memory.max").write_text(str(limit))
    except OSError:
        return False
    return True


def _move_to(group: Path) -> None:
    with contextlib.suppress(OSError):
        (group / "cgroup.procs").write_text(str(os.getpid()))


def _message(limit: int | None) -> str:
    """`limit` is the step's own, if that is what it reached."""
    if limit is None:
        return f"The whole machine had no memory left, and the system ended the step. {_WHERE}"
    return f"It reached its limit of {limit / GIGABYTE:.3g} GB. {_WHERE}"


def _events(cgroup: Path) -> tuple[int, bool]:
    """How many processes of the cgroup were killed for lack of memory, by whichever limit, and
    whether its own limit was ever what an allocation failed on.
    """
    counts: dict[str, str] = {}
    with contextlib.suppress(OSError, ValueError):
        lines = (cgroup / "memory.events").read_text().splitlines()
        counts = dict(line.split() for line in lines)
    return int(counts.get("oom_kill", 0)), int(counts.get("oom", 0)) > 0


def _processes(cgroup: Path) -> list[int]:
    """Those of the cgroup and of any below it."""
    found = []
    for file in (cgroup / "cgroup.procs", *cgroup.glob("**/*/cgroup.procs")):
        with contextlib.suppress(OSError):
            found += [int(pid) for pid in file.read_text().split()]
    return found


def _own_cgroup() -> Path | None:
    with contextlib.suppress(OSError):
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):  # cgroup v2's
                return _CGROUPS / line.removeprefix("0::").lstrip("/")
    return None


def _in_scope(name: str) -> Path | None:
    """This process's cgroup, if it is the scope of this name."""
    cgroup = _own_cgroup()
    return cgroup if cgroup is not None and cgroup.name == name else None


def _moved_to(name: str) -> Path | None:
    """The scope's cgroup once systemd has moved this process into it, or None if it hasn't
    within MOVE_SECONDS.
    """
    deadline = time.monotonic() + MOVE_SECONDS
    while (cgroup := _in_scope(name)) is None and time.monotonic() < deadline:
        time.sleep(0.005)
    return cgroup


def _is_limited(cgroup: Path) -> bool:
    try:
        return (cgroup / "memory.max").read_text().strip() != "max"
    except OSError:  # the user manager was not given the memory controller
        return False


def _properties(name: str) -> dict[str, str]:
    wanted = "--property=LoadState,ActiveState,Result,MemoryPeak,ControlGroup"
    shown = _systemctl("show", wanted, name) or ""
    return dict(line.split("=", 1) for line in shown.splitlines() if "=" in line)


def _systemctl(*arguments: str) -> str | None:
    return _call(["systemctl", "--user", *arguments]).printed


def _call(command: list[str]) -> Reply:
    environment = dict(os.environ)
    # Where systemd puts it: cdeck may have been started without it, as by cron.
    environment.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        done = subprocess.run(
            command,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=CALL_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Reply(timed_out=True)
    except (OSError, subprocess.SubprocessError, ValueError):
        return Reply()
    return Reply(done.stdout) if done.returncode == 0 else Reply(refused=True)
