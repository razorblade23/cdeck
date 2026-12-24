"""What a Workflow file's new text widens, of its Grants and its Trigger (ADR-0022).

The new text need not be a valid Workflow, so whatever can be read of it is compared and the
rest is passed over. Step limits and `changes_files` are not compared.
"""

from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple

from cdeck.board import labels
from cdeck.workflows import files
from cdeck.workflows.step_children import child_lists

_SWITCHES = (("web_tools", "web tools"), ("unix_sockets", "Unix sockets"))

# How long Claude Code lets the Agent give a command where no Grant says: BASH_MAX_TIMEOUT_MS,
# which its adapter sets, with the default timeout, only for a Grant's command timeout.
_UNGRANTED_MINUTES = 10


def widenings(before: Mapping[str, Any] | None, text: str) -> list[str]:
    """Each way the text widens `before`, in words for the user.

    `before` is the document of a valid Workflow, or None where there is none, as for a file
    that is invalid or not there yet: then everything in the text counts as added. Text that
    can't be read widens nothing, as it can't run.
    """
    after, _ = files.load(text)
    if not isinstance(after, dict):
        return []
    before = before or {}
    return [
        *_grant_changes(_mapping(before, "grants"), _mapping(after, "grants")),
        *_step_changes(_step_grants(before.get("steps")), _step_grants(after.get("steps"))),
        *_server_changes(_mapping(before, "mcp_servers"), _mapping(after, "mcp_servers")),
        *_step_changes(
            _step_servers(before.get("steps")),
            _step_servers(after.get("steps")),
            "MCP server",
        ),
        *_trigger_changes(before.get("trigger"), after.get("trigger")),
    ]


class _Reach(NamedTuple):
    """What one Grant gives, as far as it can be read."""

    listed: list[tuple[str, str]]  # each domain and read path, with which of the two it is
    switches: list[str]  # those that are on
    minutes: float | None  # the command timeout
    caches: dict[str, str]  # variable name to path


def _reach(grant: Any) -> _Reach:
    given = grant if isinstance(grant, Mapping) else {}
    minutes = given.get("command_minutes")
    caches = {
        name: path
        for name, path in _mapping(given, "caches").items()
        if isinstance(name, str) and isinstance(path, str)
    }
    return _Reach(
        [
            (kind, value)
            for key, kind in (("domains", "domain"), ("read", "read path"))
            for value in _strings(given, key)
        ],
        # On if true of anything, as a Run adds Grants up.
        [name for key, name in _SWITCHES if given.get(key)],
        minutes if type(minutes) in (int, float) else None,
        caches,
    )


def _grant_changes(before: Mapping, after: Mapping) -> Iterator[str]:
    for name, grant in after.items():
        new = _reach(grant)
        if name not in before:
            whole = [f"{kind} {value!r}" for kind, value in new.listed] + new.switches
            if new.minutes is not None:
                whole.append(f"command timeout of {_minutes(new.minutes)}")
            whole += [f"cache {cache!r} at {path!r}" for cache, path in new.caches.items()]
            given = f": {', '.join(whole)}" if whole else ""
            yield f"Grant {name!r} is added{given}."
            continue
        old = _reach(before[name])
        for kind, value in new.listed:
            if (kind, value) not in old.listed:
                yield f"Grant {name!r} gains the {kind} {value!r}."
        for switch in new.switches:
            if switch not in old.switches:
                yield f"Grant {name!r} gains {switch}."
        for cache, path in new.caches.items():
            if cache not in old.caches:
                yield f"Grant {name!r} gains the cache {cache!r} at {path!r}."
            elif old.caches[cache] != path:
                yield f"Grant {name!r} moves the cache {cache!r} to {path!r}."
        # Without one the Agent's own default holds, so giving one counts as a longer one.
        if new.minutes is not None and (old.minutes is None or new.minutes > old.minutes):
            yield f"Grant {name!r} gets a longer command timeout: {_minutes(new.minutes)}."
        if new.minutes is None and old.minutes is not None and old.minutes < _UNGRANTED_MINUTES:
            yield (
                f"Grant {name!r} loses its command timeout of {_minutes(old.minutes)}, so a "
                f"command may run longer: up to {_minutes(_UNGRANTED_MINUTES)}."
            )


def _minutes(minutes: float) -> str:
    return f"{minutes} minute" + ("" if minutes == 1 else "s")


def _step_grants(steps: Any) -> dict[str, list[str]]:
    """The Grants each Agent step names, and each Combine or Delegate step's `resolve`, and each
    block of a Merge step, by the Step (and block) in words, branches included.
    """
    found: dict[str, list[str]] = {}
    for step in _steps(steps):
        step_id = repr(str(step.get("id")))
        if step.get("type") == "agent":
            blocks = [(f"Agent step {step_id}", step)]
        elif step.get("type") in ("combine", "delegate"):
            kind = str(step["type"]).capitalize()
            blocks = [(f"{kind} step {step_id}", _mapping(step, "resolve"))]
        elif step.get("type") == "merge":  # two blocks, so each is named
            blocks = [
                (f"Merge step {step_id} (`{key}`)", _mapping(step, key))
                for key in ("resolve", "fix_checks")
            ]
        else:
            continue
        for name, settings in blocks:
            names = found.setdefault(name, [])
            names += [grant for grant in _strings(settings, "grants") if grant not in names]
    return found


def _steps(steps: Any) -> Iterator[Mapping]:
    """Like `files.walk`, of Steps that may have any shape."""
    if not isinstance(steps, list):
        return
    for step in steps:
        if isinstance(step, Mapping):
            yield step
            for _, branch in child_lists(step):
                yield from _steps(branch)


def _step_changes(
    before: dict[str, list[str]], after: dict[str, list[str]], what: str = "Grant"
) -> Iterator[str]:
    for step, names in after.items():
        for name in names:
            if name not in before.get(step, []):
                yield f"{step} now names the {what} {name!r}."


def _step_servers(steps: Any) -> dict[str, list[str]]:
    """The MCP servers each Agent step names, by the Step in words, branches included."""
    found: dict[str, list[str]] = {}
    for step in _steps(steps):
        if step.get("type") == "agent":
            names = found.setdefault(f"Agent step {str(step.get('id'))!r}", [])
            names += [n for n in _strings(step, "mcp_servers") if n not in names]
    return found


_SERVER_FIELDS = ("command", "env", "grants", "tools")


def _server_changes(before: Mapping, after: Mapping) -> Iterator[str]:
    """A server that is new, or has any field of its block changed, widens (ADR-0058)."""
    for name, block in after.items():
        if name not in before:
            yield f"MCP server {name!r} is added."
            continue
        old = before[name]
        changed = [field for field in _SERVER_FIELDS if _field(block, field) != _field(old, field)]
        if changed:
            yield f"MCP server {name!r} changes its {', '.join(changed)}."


def _field(block: Any, field: str) -> Any:
    return block.get(field) if isinstance(block, Mapping) else None


def _trigger_changes(before: Any, after: Any) -> Iterator[str]:
    if not isinstance(after, Mapping):
        return
    label = after.get("label")
    enabled = after.get("enabled", True) is not False
    if not isinstance(before, Mapping):
        switched = "" if enabled else ", switched off,"
        yield f"A Trigger is added{switched} for the label {label!r}."
        return
    if enabled and before.get("enabled", True) is False:
        yield "The Trigger is switched on."
    old = before.get("label")
    if isinstance(label, str) and isinstance(old, str) and labels.fold(label) != labels.fold(old):
        yield f"The Trigger's label changes from {old!r} to {label!r}."


def _mapping(holder: Any, key: str) -> Mapping:
    found = holder.get(key) if isinstance(holder, Mapping) else None
    return found if isinstance(found, Mapping) else {}


def _strings(holder: Any, key: str) -> list[str]:
    found = holder.get(key) if isinstance(holder, Mapping) else None
    return [i for i in found if isinstance(i, str)] if isinstance(found, list) else []
