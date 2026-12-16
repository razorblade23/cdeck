"""The record of an Attempt that cdeck and the supervisor share (ADR-0019): its directory, the
files cdeck reads, starting the supervisor and telling whether it still lives.
"""

import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, NamedTuple

from cdeck import data_dir
from cdeck.agents import supervisor

logger = logging.getLogger(__name__)

# What the user's Cancel writes in the `cancel` file; anything else is cdeck's own doing.
USER_CANCEL = "you"

# Children cdeck started and has not yet seen end, which it reaps so that none stays a zombie.
_children: list[subprocess.Popen] = []
# Held to change the list or poll a child, from whichever thread. A child's id can't be given to
# another process until it is reaped, so one that polls as running still has its own.
_children_lock = threading.Lock()


def runs_directory() -> Path:
    return Path(data_dir.data_directory()) / "runs"


def attempt_directory(run_id: int, step_id: int, number: int, conversation_id: str) -> Path:
    """Where a new Attempt's record goes. Run and Step ids are given out again once deleted,
    while the record may stay; the conversation id is what no other Attempt has had.
    """
    return runs_directory() / str(run_id) / f"step-{step_id}-attempt-{number}-{conversation_id}"


def write_request(directory: Path, request: dict[str, Any]) -> None:
    """Make the Attempt's directory, private as its files may hold what the step was told, and
    write the request in it.
    """
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with open(
        os.open(directory / "request.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as f:
        json.dump(request, f)


def start_supervisor(directory: Path, adapter_path: str) -> int:
    """Run the supervisor of the Attempt apart from cdeck, and return its process id.

    Raises OSError if it can't be run.
    """
    process = subprocess.Popen(
        # Isolated, and without site packages: the supervisor imports only the standard library.
        [sys.executable, "-I", "-S", supervisor.__file__, str(directory), adapter_path],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd="/",
        # A session of its own: it must outlive cdeck, and a signal meant for cdeck is not its.
        start_new_session=True,
    )
    with _children_lock:
        _children.append(process)
    return process.pid


def reap_children() -> None:
    with _children_lock:
        _children[:] = [process for process in _children if process.poll() is None]


def _running_child(pid: int, directory: Path) -> bool:
    """Whether the process is a supervisor of this Attempt that cdeck started and that has not
    ended.
    """
    with _children_lock:
        return any(
            process.pid == pid and process.args[-2] == str(directory) and process.poll() is None
            for process in _children
        )


def supervisor_alive(pid: int | None, directory: Path) -> bool:
    """Whether the process is still the supervisor of this Attempt, and not one that has ended
    and whose id another program now has.
    """
    if pid is None:
        return False
    # Just after it starts, a process's command line may not yet read with its arguments.
    if _running_child(pid, directory):
        return True
    # One that an earlier cdeck started (ADR-0015) is known by its command line.
    try:
        command = Path(f"/proc/{pid}/cmdline").read_bytes()
    except FileNotFoundError:
        if Path("/proc/self").exists():  # there is a /proc, and no such process in it
            return False
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    except OSError:
        return False
    return str(directory).encode() in command.split(b"\0")  # a whole argument of it


def remove_left_temporary(directory: Path) -> None:
    """Remove the temporary directory that the supervisor of this Attempt made and left, because
    it was killed before it could. Only the one this Attempt's `status.json` names, and only if
    it is named as the supervisor names them and the supervisor is gone: never a path found by
    looking in the system's temporary directory, which other programs share.
    """
    status = read_json(directory, "status.json")
    if status is None:
        return
    left, pid = status.get("temporary_directory"), status.get("pid")
    if not isinstance(left, str) or not isinstance(pid, int) or isinstance(pid, bool):
        return
    path = Path(left)
    if not path.is_absolute() or not path.name.startswith(supervisor.TEMPORARY_PREFIX):
        return
    if supervisor_alive(pid, directory):
        return
    shutil.rmtree(path, ignore_errors=True)


def remove_all_left_temporary() -> None:
    """Do so for every Attempt record in the runs directory, going by its files and not the
    database, which does not hold the record of a deleted Task's step that was still stopping. One
    that can't be read does not stop the rest.
    """
    for directory in sorted(runs_directory().glob("*/step-*")):
        try:
            remove_left_temporary(directory)
        except Exception:
            logger.exception("Removing what a step left in %s", directory)


def read_json(directory: Path, name: str) -> dict[str, Any] | None:
    """A file of the record that holds one JSON object, or None if there is none to read yet."""
    try:
        value = json.loads((directory / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_events(directory: Path) -> list[dict[str, Any]]:
    """The events of the Attempt so far, oldest first. A line not yet written whole is left out."""
    events = []
    try:
        text = (directory / "events.jsonl").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def cancelled_by_user(directory: Path) -> bool:
    """Whether the `cancel` file that ended the Attempt says the user asked for it, as opposed to
    cdeck, for a rule of its own (the supervisor looks only for the file, not what it holds).
    """
    try:
        return (directory / "cancel").read_text(encoding="utf-8").strip() == USER_CANCEL
    except OSError:
        return False


# --- Steering (ADR-0027) -----------------------------------------------------------------------

STEERING_FILE = "steer-{id}.json"
# The event kinds the supervisor adds to `events.jsonl` for a Steering message, each with `id` and
# `text`.
STEERING_SENT = "steering_sent"
STEERING_DELIVERED = "steering_delivered"
STEERING_NOT_DELIVERED = "steering_not_delivered"
# The most characters a Steering message may have.
STEERING_LIMIT = 2000


def takes_steering(directory: Path) -> bool:
    """Whether the Attempt's supervisor says in `status.json` that it takes Steering messages. One
    of an earlier version, or one that has not yet written it, doesn't.
    """
    status = read_json(directory, "status.json")
    return bool(status and status.get("steering") is True)


def write_steering(directory: Path, message_id: str, text: str) -> None:
    """Hand the supervisor a Steering message, as a file it finds whole or not at all."""
    path = directory / STEERING_FILE.format(id=message_id)
    temporary = path.with_name(f"{path.name}.tmp")  # not matched by the supervisor's search
    temporary.write_text(json.dumps({"id": message_id, "text": text}), encoding="utf-8")
    os.replace(temporary, path)


def _steering_files(directory: Path) -> list[Path]:
    """The Steering message files of an Attempt, oldest first."""
    found = []
    for file in directory.glob(STEERING_FILE.format(id="*")):
        with contextlib.suppress(OSError):  # one that vanished since the glob is not there
            found.append(((file.stat().st_mtime_ns, file.name), file))
    return [file for _, file in sorted(found, key=lambda item: item[0])]


def _steering_id(file: Path) -> str:
    prefix, suffix = STEERING_FILE.split("{id}")
    return file.name.removeprefix(prefix).removesuffix(suffix)


def steering_state(directory: Path, ended: bool = False) -> str | None:
    """The state of the Attempt's latest Steering message: `pending` until the Agent's stream has
    echoed it, then `delivered`, or `not_delivered` where the supervisor says it never was (or,
    for an Attempt that `ended`, where nothing says so); None where there is none. Worked out
    from the record: the files cdeck wrote, and the events the supervisor added.
    """
    files = _steering_files(directory)
    if not files:
        return None
    message_id = _steering_id(files[-1])
    kinds = {e.get("kind") for e in read_events(directory) if e.get("id") == message_id}
    if STEERING_DELIVERED in kinds:
        return "delivered"
    if STEERING_NOT_DELIVERED in kinds or ended:
        return "not_delivered"
    return "pending"


class CarriedMessage(NamedTuple):
    """A Steering message of an earlier Attempt, as the next one is told of it."""

    text: str
    delivered: bool


def steering_messages(directory: Path) -> list[CarriedMessage]:
    """The text of each Steering message of an Attempt that has ended, oldest first, and whether
    it was Delivered: one that no `steering_delivered` event has the id of was not.
    """
    delivered = {e.get("id") for e in read_events(directory) if e.get("kind") == STEERING_DELIVERED}
    found = []
    for file in _steering_files(directory):
        message = read_json(directory, file.name)
        if message is not None:
            text = str(message.get("text", ""))
            found.append(CarriedMessage(text, message.get("id") in delivered))
    return found
