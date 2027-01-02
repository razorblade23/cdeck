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
from cdeck.agents import step_scope, supervisor

logger = logging.getLogger(__name__)

# What the user's Cancel writes in the `cancel` file; anything else is cdeck's own doing.
USER_CANCEL = "you"

# Children cdeck started and has not yet seen end, which it reaps so that none stays a zombie.
_children: list[subprocess.Popen] = []
# Held to change the list or poll a child, from whichever thread. A child's id can't be given to
# another process until it is reaped, so one that polls as running still has its own.
_children_lock = threading.Lock()

# Temporary directories of killed supervisors that could not be removed whole, each with how many
# more times to try: one that never can be, as for its permissions, is not walked for ever.
_unremoved: dict[Path, int] = {}
REMOVAL_RETRIES = 100
_unremoved_lock = threading.Lock()


class Supervised(NamedTuple):
    """The files of one kind of supervisor: its status, its outcome, and cdeck's own record that
    it has closed the scope the supervisor left.
    """

    status: str
    outcome: str
    closed: str


CLOSED_FILE = "scope-closed.json"
VERIFY_CLOSED_FILE = "verify-scope-closed.json"
ATTEMPT = Supervised("status.json", "outcome.json", CLOSED_FILE)
VERIFY = Supervised("verify-status.json", "verify-outcome.json", VERIFY_CLOSED_FILE)


class _Unclosed(NamedTuple):
    """A scope still to be closed, and how many more times to try."""

    directory: Path
    supervised: Supervised
    limit: int | None
    tries: int


# Scopes to be closed at a later look, by name, and the records to remove once theirs are. The
# lock is held only to read or change these, never while systemd is asked.
_unclosed: dict[str, _Unclosed] = {}
_to_discard: set[Path] = set()
_unclosed_lock = threading.Lock()
CLOSE_RETRIES = 100
# Held to close a scope and record what was learnt, so that a second caller finds the record.
_closing_lock = threading.Lock()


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
    if others := request.get("other_tasks"):
        # Apart from the request, which is kept: the supervisor removes it once it has read it.
        write_json(directory, supervisor.OTHER_TASKS_FILE, others["files"])
        request = {**request, "other_tasks": {"placeholder": others["placeholder"]}}
    with open(
        os.open(directory / "request.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as f:
        json.dump(request, f)


def write_json(directory: Path, name: str, content: dict[str, Any]) -> None:
    """Write a file of the record, private, over any there was."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    with open(os.open(directory / name, flags, 0o600), "w") as file:
        json.dump(content, file)


def start_supervisor(directory: Path, adapter_path: str, *, verify: bool = False) -> int:
    """Run the supervisor of the Attempt apart from cdeck, and return its process id. With
    `verify`, it runs the step's Verify commands.

    Raises OSError if it can't be run.
    """
    process = subprocess.Popen(
        # Isolated, and without site packages: the supervisor imports only the standard library.
        [
            sys.executable,
            "-I",
            "-S",
            supervisor.__file__,
            *(["--verify"] if verify else []),
            str(directory),
            adapter_path,
        ],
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


def clean_up_after_supervisor(directory: Path, *, ask: bool = True) -> bool:
    """Clean up what the supervisors of this Attempt left, if anything: first close the scope of
    one that was killed or ran out of memory, which ends what is still running in it, then remove
    the temporary directory. Only what this Attempt's status files name. A failure is logged, not
    raised, and tried again (see `retry_closings` and `retry_removals`). Systemd is asked nothing
    after an ordinary end. Whether it answered what it was asked; without `ask`, a scope to close
    is only noted for later.
    """
    answered = True
    for supervised in (ATTEMPT, VERIFY):
        try:
            answered &= _close_left_scope(directory, supervised, ask and answered)
            _remove_left_temporary_directory(directory, supervised)
        except Exception:
            logger.exception("Cleaning up after the supervisor of the step in %s", directory)
    return answered


def discard(directory: Path) -> None:
    """Remove the record of an Attempt whose supervisor has gone, with what it left. Systemd is
    asked nothing, as the caller may hold the write lock: a record that names a scope still to be
    closed is kept until a later look has closed it.
    """
    to_close = False
    for supervised in (ATTEMPT, VERIFY):
        try:
            if (left := _left_scope(directory, supervised)) is not None:
                to_close = True
                _close_later(directory, supervised, *left)
            _remove_left_temporary_directory(directory, supervised)
        except Exception:
            logger.exception("Cleaning up after the supervisor of the step in %s", directory)
    if to_close:
        with _unclosed_lock:
            _to_discard.add(directory)
    else:
        shutil.rmtree(directory, ignore_errors=True)


def _left_scope(directory: Path, supervised: Supervised) -> tuple[str, int | None] | None:
    """The scope these supervisors left for cdeck to close, and its limit: that of one that was
    killed, or ran out of memory, after which systemd keeps it until asked, or could not tell
    whether the scope was made. None if there is none.
    """
    status = read_json(directory, supervised.status) or {}
    name, pid = status.get("scope"), status.get("pid")
    if not isinstance(name, str) or not isinstance(pid, int):
        return None
    if (read_json(directory, supervised.closed) or {}).get("scope") == name:
        return None
    outcome = read_json(directory, supervised.outcome)
    if outcome is None:
        if supervisor_alive(pid, directory):
            return None
        outcome = read_json(directory, supervised.outcome)  # written as it ended
    ordinary = not (status.get("scope_unsure") or (outcome or {}).get("ran_out_of_memory"))
    if outcome is not None and ordinary:
        return None
    limit = status.get("memory_limit")
    return name, limit if isinstance(limit, int) else None


def _close_later(directory: Path, supervised: Supervised, name: str, limit: int | None) -> None:
    with _unclosed_lock:
        _unclosed.setdefault(name, _Unclosed(directory, supervised, limit, CLOSE_RETRIES))


def _close_left_scope(directory: Path, supervised: Supervised, ask: bool) -> bool:
    """Close the scope these supervisors left, if any, once. One that could not be closed, or
    without `ask` was not tried, is left to `retry_closings`. Whether systemd answered.
    """
    with _closing_lock:
        left = _left_scope(directory, supervised)
        if left is None:
            return True
        name, limit = left
        with _unclosed_lock:
            if name in _unclosed:
                return True  # tried at each look
        closing = _close(directory, supervised, name, limit) if ask else None
        if closing is None or not closing.done:
            _close_later(directory, supervised, name, limit)
        return closing is None or closing.answered


def _close(
    directory: Path, supervised: Supervised, name: str, limit: int | None
) -> step_scope.Closing:
    """Close the scope, and once that is done, record what memory had to do with its end, for
    whoever looks at the Attempt. `_closing_lock` is held.
    """
    closing = step_scope.close(name, limit)
    # Verify commands started again since have a status that names their own scope.
    if closing.done and (read_json(directory, supervised.status) or {}).get("scope") == name:
        record = {"scope": name, "out_of_memory": closing.message}
        write_json(directory, supervised.closed, record)
    return closing


def retry_closings() -> None:
    """Try again to close the scopes that could not be, and remove the records that waited for
    that. Once systemd can't be asked, no more are tried this time, and each still loses a try.
    """
    with _closing_lock:
        with _unclosed_lock:
            waiting = list(_unclosed.items())
        answered = True
        for name, scope in waiting:
            done = False
            if answered:
                try:
                    closing = _close(scope.directory, scope.supervised, name, scope.limit)
                    done, answered = closing.done, closing.answered
                except Exception:
                    logger.exception("Closing the scope %s", name)
            with _unclosed_lock:
                if not done and scope.tries > 1:
                    _unclosed[name] = scope._replace(tries=scope.tries - 1)
                    continue
                del _unclosed[name]
                if not done:
                    _to_discard.discard(scope.directory)  # whose record then stays
                    logger.warning("Could not close the scope %s, which a step left", name)
    _discard_closed()


def _discard_closed() -> None:
    with _unclosed_lock:
        held = {scope.directory for scope in _unclosed.values()}
        closed = _to_discard - held
        _to_discard.difference_update(closed)
    for directory in closed:
        shutil.rmtree(directory, ignore_errors=True)
        with contextlib.suppress(OSError):
            directory.parent.rmdir()  # only if empty: the Run's


def out_of_memory(directory: Path, supervised: Supervised = ATTEMPT) -> str | None:
    """What to tell the user if the scope that cdeck closed after the Attempt's supervisor, or
    that of `supervised`, had run out of memory, else None.
    """
    closed = read_json(directory, supervised.closed) or {}
    if closed.get("scope") != (read_json(directory, supervised.status) or {}).get("scope"):
        return None
    return closed.get("out_of_memory")


def _remove_left_temporary_directory(directory: Path, supervised: Supervised) -> None:
    """Remove the temporary directory that the supervisor made and left, only if it is named as
    the supervisor names them and the supervisor is gone: never a path found by looking in the
    system's temporary directory, which other programs share.
    """
    status = read_json(directory, supervised.status) or {}
    pid = status.get("pid")
    if not isinstance(pid, int):
        return
    left = status.get("temporary_directory")
    if not isinstance(left, str):
        return
    path = Path(left)
    if not path.is_absolute() or not path.name.startswith(supervisor.TEMPORARY_PREFIX):
        return
    if not supervisor_alive(pid, directory):
        _remove(path)


def _remove(path: Path) -> None:
    """Remove it, or note it to be tried again if some of it is still there."""
    shutil.rmtree(path, ignore_errors=True)
    with _unremoved_lock:
        tries = _unremoved.pop(path, REMOVAL_RETRIES)
        if not path.exists():
            return
        if tries:
            _unremoved[path] = tries - 1
        else:
            logger.warning("Could not remove %s, which a killed supervisor left", path)


def retry_removals() -> None:
    """Try again to remove what could not be: the Agent of a killed supervisor may go on for a
    while, writing in its temporary directory as it is removed.
    """
    with _unremoved_lock:
        paths = list(_unremoved)
    for path in paths:
        _remove(path)


def clean_up_after_all_supervisors() -> None:
    """Clean up what any Attempt's killed supervisor left, going by the records on disk and not the
    database, which does not hold the record of a deleted Task's step that was still stopping.
    """
    try:
        directories = sorted(runs_directory().glob("*/step-*"))
    except Exception:
        logger.exception("Listing the records of Attempts")
        return
    asking = True  # not of a systemd that does not answer, for each of many records
    for directory in directories:
        asking = clean_up_after_supervisor(directory, ask=asking) and asking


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
    """A Steering message of an earlier Attempt, as the next one is told of it. `about` is, in a
    Combine step, the merge that Attempt was for, in words, and None in any other.
    """

    text: str
    delivered: bool
    about: str | None = None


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
