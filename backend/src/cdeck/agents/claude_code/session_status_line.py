"""The Claude Code adapter's other program that runs inside a Session: the status line command
cdeck gives its `claude`. It records the context use and plan limits Claude Code reports on the
Agent's tmux pane (ADR-0005), through `cdeck.agents.reporting`, and then becomes the
status line command the user would otherwise have had, if any.

Claude Code runs this file as a program, with cdeck's interpreter, with the report as JSON on
standard input, and shows what it prints. So, like `session_hook`, it imports only the standard
library and that module, and little of them.
"""

import contextlib
import json
import os
import signal
import sys
import time
from collections.abc import Collection, Mapping
from typing import Literal, NoReturn, cast

if __package__:
    from cdeck.agents import reporting
else:  # run by path, as a Session does, with nothing of cdeck's to be found
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import reporting  # ty: ignore[import-not-found]  # the path is added above, at run time

# The settings files `claude` can be told to load, by its names for them.
SETTING_SOURCES = ("user", "project", "local")
MAX_TOKENS = 1e12


def record_after(
    before: reporting.UsageRecord | None, data: Mapping, now: float
) -> reporting.UsageRecord:
    """The Session's record once Claude Code has reported `data`. The context figure and the model
    are replaced, even by unknown ones. A window the report lacks, or one it only repeats, stays
    as it was.
    """
    after = reporting.UsageRecord(
        context=_context(data), five_hour=None, seven_day=None, model=_model(data)
    )
    limits = data.get("rate_limits")
    # Claude Code names the windows as the record does.
    for name in reporting.WINDOWS:
        # The import by path below leaves `reporting` partly unknown, and the name with it.
        window = cast('Literal["five_hour", "seven_day"]', name)
        last = before[window] if before else None
        found = _limit(limits.get(window) if isinstance(limits, dict) else None, now)
        repeated = last and found and {**found, "reported_at": last["reported_at"]} == last
        after[window] = last if found is None or repeated else found
    return after


def _model(data: Mapping) -> str | None:
    """The name of the model in use, if the report tells it: its display name, else its id."""
    model = data.get("model")
    if not isinstance(model, dict):
        return None
    return reporting.model_name(model.get("display_name")) or reporting.model_name(model.get("id"))


def _context(data: Mapping) -> int | None:
    """The percentage of the context window in use, if the report tells it."""
    window = data.get("context_window")
    if not isinstance(window, dict):
        return None
    usage = window.get("current_usage")
    # None until the first response, and None or all zeros after `/compact` until the next one.
    if not isinstance(usage, dict) or not any(
        reporting.number_up_to(n, MAX_TOKENS) for n in usage.values()
    ):
        return None
    used = reporting.number_up_to(window.get("used_percentage"), reporting.MAX_PERCENTAGE)
    return None if used is None else reporting.whole_percentage(used)


def _limit(window: object, now: float) -> reporting.LimitRecord | None:
    """The window of a report, if it holds one."""
    if not isinstance(window, dict):
        return None
    used = reporting.number_up_to(window.get("used_percentage"), reporting.MAX_PERCENTAGE)
    resets_at = reporting.number_up_to(window.get("resets_at"), reporting.MAX_TIME)
    if used is None or resets_at is None:
        return None
    return reporting.LimitRecord(
        used=reporting.whole_percentage(used), resets_at=resets_at, reported_at=now
    )


def record_report(tmux: str, report: bytes) -> None:
    """Bring the record on the tmux pane this runs in up to date with the report, if it is the
    Agent's pane of one of cdeck's Sessions.
    """
    data = json.loads(report)
    if not isinstance(data, dict):
        return
    with reporting.own_pane(tmux, reporting.USAGE) as found:
        if found is None:
            return
        pane, [recorded] = found
        before = reporting.decode_usage(recorded)
        after = record_after(before, data, time.time())
        if after != before:
            value = reporting.encode_usage(after)
            reporting.run_tmux(tmux, "set-option", "-p", "-t", pane, reporting.USAGE, value)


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
        and reporting.number_up_to(setting.get("padding", 0), MAX_TOKENS) is not None
        and reporting.number_up_to(interval, reporting.MAX_TIME) is not None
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
