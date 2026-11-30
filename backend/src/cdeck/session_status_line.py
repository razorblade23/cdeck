"""The other part of the Session host adapter that runs inside a Session: the status line command
cdeck gives its `claude`. It records the context use and plan limits Claude Code reports on the
Session's own tmux session (ADR-0005), and then becomes the status line command the user would
otherwise have had, if any.

Claude Code runs this file as a program, with cdeck's interpreter, with the report as JSON on
standard input, and shows what it prints. So, like `session_hook`, it imports only the standard
library, and little of it.
"""

import contextlib
import json
import os
import signal
import sys
import time
from collections.abc import Collection, Mapping
from typing import NoReturn, TypedDict

if __package__:
    from cdeck import session_hook
else:  # run by path, as a Session does, with nothing of cdeck's to be found
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
    import session_hook

# A tmux session option holding what the Session has reported of context use and plan limits: a
# `UsageRecord` as JSON without spaces.
USAGE = "@cdeck_usage"
# The windows of the plan limits, by the names Claude Code gives them.
WINDOWS = ("five_hour", "seven_day")
# The settings files `claude` can be told to load, by its names for them.
SETTING_SOURCES = ("user", "project", "local")
MAX_PERCENTAGE = 1000  # past which a figure is nonsense
MAX_TIME = 1e11  # Unix time far enough off to be nonsense
MAX_TOKENS = 1e12


class LimitRecord(TypedDict):
    """The use of one window of the plan limits."""

    used: int  # whole percent
    resets_at: float  # Unix time
    reported_at: float  # Unix time; when the Session first reported these figures


class UsageRecord(TypedDict):
    """What a Session has reported of context use and plan limits."""

    context: int | None  # whole percent used; None while unknown
    five_hour: LimitRecord | None  # None until the Session reports the window
    seven_day: LimitRecord | None


def record_after(before: UsageRecord | None, data: Mapping, now: float) -> UsageRecord:
    """The Session's record once Claude Code has reported `data`. The context figure is replaced,
    even by an unknown one. A window the report lacks, or one it only repeats, stays as it was.
    """
    after = UsageRecord(context=_context(data), five_hour=None, seven_day=None)
    limits = data.get("rate_limits")
    for window in WINDOWS:
        last = before[window] if before else None
        found = _limit(limits.get(window) if isinstance(limits, dict) else None, now)
        repeated = last and found and {**found, "reported_at": last["reported_at"]} == last
        after[window] = last if found is None or repeated else found
    return after


def _context(data: Mapping) -> int | None:
    """The percentage of the context window in use, if the report tells it."""
    window = data.get("context_window")
    if not isinstance(window, dict):
        return None
    usage = window.get("current_usage")
    # None until the first response, and None or all zeros after `/compact` until the next one.
    if not isinstance(usage, dict) or not any(_number(n, MAX_TOKENS) for n in usage.values()):
        return None
    used = _number(window.get("used_percentage"), MAX_PERCENTAGE)
    return None if used is None else _whole(used)


def _limit(window: object, now: float) -> LimitRecord | None:
    """The window of a report, if it holds one."""
    if not isinstance(window, dict):
        return None
    used = _number(window.get("used_percentage"), MAX_PERCENTAGE)
    resets_at = _number(window.get("resets_at"), MAX_TIME)
    if used is None or resets_at is None:
        return None
    return LimitRecord(used=_whole(used), resets_at=resets_at, reported_at=now)


def _number(value: object, most: float) -> float | None:
    """The value, if it is a number from 0 to `most`."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= most:
        return None
    return value


def _whole(percentage: float) -> int:
    return int(percentage + 0.5)  # half up, where `round` would go to the even one


def encode_usage(record: UsageRecord) -> str:
    """The value of the `USAGE` option."""
    return json.dumps(record, separators=(",", ":"))


def decode_usage(value: str) -> UsageRecord | None:
    """The record a value of the `USAGE` option holds; None if it holds none. A figure in it that
    cannot be what cdeck wrote is left out.
    """
    try:
        found = json.loads(value)
    except (ValueError, RecursionError):
        return None
    if not isinstance(found, dict):
        return None
    context = _number(found.get("context"), MAX_PERCENTAGE)
    record = UsageRecord(
        context=None if context is None else _whole(context), five_hour=None, seven_day=None
    )
    for window in WINDOWS:
        record[window] = _recorded_limit(found.get(window))
    return record


def _recorded_limit(recorded: object) -> LimitRecord | None:
    if not isinstance(recorded, dict):
        return None
    used = _number(recorded.get("used"), MAX_PERCENTAGE)
    resets_at = _number(recorded.get("resets_at"), MAX_TIME)
    reported_at = _number(recorded.get("reported_at"), MAX_TIME)
    if used is None or resets_at is None or reported_at is None:
        return None
    return LimitRecord(used=_whole(used), resets_at=resets_at, reported_at=reported_at)


def record_report(tmux: str, report: bytes) -> None:
    """Bring the record on the tmux session this runs in up to date with the report, if the session
    is one of cdeck's.
    """
    data = json.loads(report)
    if not isinstance(data, dict):
        return
    with session_hook.own_session(tmux, USAGE) as found:
        if found is None:
            return
        session, [recorded] = found
        before = decode_usage(recorded)
        after = record_after(before, data, time.time())
        if after != before:
            session_hook.run_tmux(tmux, "set-option", "-t", session, USAGE, encode_usage(after))


def is_inline(source: str) -> bool:
    """Whether a value of `--settings` is the JSON itself rather than the path of a file of it."""
    text = source.strip()
    return text.startswith("{") and text.endswith("}")


def read_settings(source: str, working_dir: str) -> dict:
    """The settings `claude --settings <source>` stands for, run in `working_dir`: the JSON itself,
    or that of the file it names.

    Raises OSError or ValueError if there are none to be had.
    """
    text = source.strip()
    if not is_inline(source):
        path = os.path.join(working_dir, source)
        if not os.path.isfile(path):  # reading anything else could wait for ever
            raise OSError(f"{path} is not a file.")
        with open(path, encoding="utf-8-sig") as file:
            text = file.read()
    try:
        settings = json.loads(text)
    except RecursionError as error:
        raise ValueError("The JSON is nested too deeply.") from error
    if not isinstance(settings, dict):
        raise ValueError("The settings are not a JSON object.")
    return settings


def user_status_line(
    working_dir: str,
    sources: Collection[str],
    flag_settings: str,
    environment: Mapping[str, str],
) -> dict | None:
    """The `statusLine` setting a `claude` run in `working_dir` would have without cdeck's, with
    these setting sources and this `--settings` of the user's, empty if there is none. None if it
    would have none. Managed settings are not looked at, as they win over cdeck's too.

    The order is Claude Code's, as observed in version 2.1.332: `--settings`, then the local
    settings of the repository's main checkout, those of `working_dir`, the Project's settings
    there, and the user's. A file that cannot be read is passed over.
    """
    candidates = [flag_settings] if flag_settings else []
    if "local" in sources:
        local = os.path.join(".claude", "settings.local.json")
        roots = (_main_checkout(working_dir), working_dir)
        candidates += [os.path.join(root, local) for root in roots if root is not None]
    if "project" in sources:
        candidates.append(os.path.join(working_dir, ".claude", "settings.json"))
    if "user" in sources:
        home = environment.get("HOME") or os.path.expanduser("~")
        config = environment.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
        candidates.append(os.path.join(config, "settings.json"))
    for candidate in candidates:
        try:
            setting = read_settings(candidate, working_dir).get("statusLine")
        except (OSError, ValueError):
            continue
        if _is_status_line(setting):
            return setting
    return None


def _is_status_line(setting: object) -> bool:
    """Whether the value of `statusLine` is one Claude Code takes. It skips the whole of a file
    with one it refuses, so an option of cdeck's copying must not be such.
    """
    if not isinstance(setting, dict) or setting.get("type") != "command":
        return False
    interval = setting.get("refreshInterval", 1)
    return (
        isinstance(setting.get("command"), str)
        and _number(setting.get("padding", 0), MAX_TOKENS) is not None
        and _number(interval, MAX_TIME) is not None
        and interval >= 1
        and isinstance(setting.get("hideVimModeIndicator", False), bool)
    )


def _main_checkout(directory: str) -> str | None:
    """The top directory of the main checkout of the git repository the directory is in, or of the
    checkout itself where that cannot be told; None outside any.
    """
    directory = os.path.abspath(directory)
    while True:
        marker = os.path.join(directory, ".git")
        if os.path.isdir(marker):
            return directory
        if os.path.isfile(marker):  # a worktree's, or a submodule's
            break
        parent = os.path.dirname(directory)
        if parent == directory:
            return None
        directory = parent
    try:
        with open(marker, encoding="utf-8") as file:
            git_dir = os.path.join(directory, file.read().removeprefix("gitdir:").strip())
        with open(os.path.join(git_dir, "commondir"), encoding="utf-8") as file:
            common = os.path.normpath(os.path.join(git_dir, file.read().strip()))
    except (OSError, ValueError):
        return directory
    return os.path.dirname(common) if os.path.basename(common) == ".git" else directory


def _become(command: str, given: bytes) -> NoReturn:
    """Turn into the shell running the command, as Claude Code would have run it, with `given` on
    its standard input. So its output, its exit status and being cancelled are all its own.
    """
    if hasattr(os, "memfd_create"):
        handle = os.memfd_create("cdeck-status-line")
    else:
        import tempfile

        handle, path = tempfile.mkstemp()
        os.unlink(path)
    with open(handle, "wb", closefd=False) as file:
        file.write(given)
    os.lseek(handle, 0, os.SEEK_SET)
    os.dup2(handle, 0)
    for name in ("SIGPIPE", "SIGXFSZ"):  # which Python ignores
        signal.signal(getattr(signal, name), signal.SIG_DFL)
    os.execve("/bin/sh", ["/bin/sh", "-c", command], _initial_environment())


def _initial_environment() -> Mapping:
    """The environment this program was given, which Python may since have added to."""
    try:
        with open("/proc/self/environ", "rb") as file:
            entries = file.read().split(b"\0")
    except OSError:
        return os.environb
    return dict(entry.split(b"=", 1) for entry in entries if b"=" in entry)


def main(tmux: str, working_dir: str, sources: str, flag_settings: str) -> None:
    report = sys.stdin.buffer.read()
    # Whatever goes wrong, the user's status line is to run.
    with contextlib.suppress(Exception):
        # First, as Claude Code cancels a run still in flight when it has more to report.
        record_report(tmux, report)
    setting = user_status_line(working_dir, sources.split(","), flag_settings, os.environ)
    if setting is not None:
        _become(setting["command"], report)


# The arguments are the path of tmux, the Session's working directory, the setting sources
# `claude` was given, with commas between them, and the user's `--settings`, empty if none.
if __name__ == "__main__":
    main(*sys.argv[1:])
