"""Backends (ADR-0028): the named places where a Model step's model runs, kept in cdeck's settings
and never in a Workflow file. Claude is the one a Model step has when it names none, and is not
kept here.

They are one AppSetting, a list, since they are read as a whole by every check of a Workflow file.
"""

import json
import re
from dataclasses import asdict, dataclass

from sqlmodel import Session

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import AppSetting
from cdeck.db import lock_out_other_changes

BACKENDS_KEY = "backends"  # its key among the AppSettings
LOCAL_CAP_KEY = "local_cap"
DEFAULT_CONTEXT_SIZE = 16384
DEFAULT_LOCAL_CAP = 1
# What a name may be: as a Step id (the schema's `name`), so that a Workflow file can name it.
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
# Claude is what naming no Backend means, so no Backend may be called so.
RESERVED_NAMES = frozenset({"claude"})


@dataclass(frozen=True)
class Backend:
    name: str
    address: str  # the base URL
    model: str
    context_size: int = DEFAULT_CONTEXT_SIZE


def list_backends(session: Session) -> list[Backend]:
    setting = session.get(AppSetting, BACKENDS_KEY)
    if setting is None or not setting.value:
        return []
    return [Backend(**item) for item in json.loads(setting.value)]


def backend_names(session: Session) -> set[str]:
    return {backend.name for backend in list_backends(session)}


def add_backend(session: Session, backend: Backend) -> Backend:
    """Set a new Backend. Raises InvalidInput for a field that can't be accepted and RuleViolation
    `backend_exists` for a name that is in use.
    """
    backend = _checked(backend)
    lock_out_other_changes(session)  # two additions must not both read the list as it was
    found = list_backends(session)
    if any(b.name == backend.name for b in found):
        raise RuleViolation("backend_exists", f"There is a Backend {backend.name!r} already.")
    _save(session, [*found, backend])
    return backend


def edit_backend(session: Session, name: str, backend: Backend) -> Backend:
    """Replace the Backend called `name`, which may also give it another name. Workflows that
    name the old one are invalid from then on. Raises NotFound `backend_not_found`.
    """
    backend = _checked(backend)
    lock_out_other_changes(session)
    found = list_backends(session)
    if not any(b.name == name for b in found):
        raise _not_found(name)
    if backend.name != name and any(b.name == backend.name for b in found):
        raise RuleViolation("backend_exists", f"There is a Backend {backend.name!r} already.")
    _save(session, [backend if b.name == name else b for b in found])
    return backend


def remove_backend(session: Session, name: str) -> None:
    """Raises NotFound `backend_not_found`. Workflows that name it are invalid from then on."""
    lock_out_other_changes(session)
    found = list_backends(session)
    if not any(b.name == name for b in found):
        raise _not_found(name)
    _save(session, [b for b in found if b.name != name])


def get_local_cap(session: Session) -> int:
    """How many Attempts on local Backends may run at once, across them (ADR-0028)."""
    setting = session.get(AppSetting, LOCAL_CAP_KEY)
    return DEFAULT_LOCAL_CAP if setting is None or not setting.value else int(setting.value)


def set_local_cap(session: Session, cap: int) -> None:
    if cap < 1:
        raise InvalidInput("local_cap_invalid", "The cap on local Attempts must be 1 or more.")
    lock_out_other_changes(session)
    _set(session, LOCAL_CAP_KEY, str(cap))
    session.commit()


def _checked(backend: Backend) -> Backend:
    name, address = backend.name.strip(), backend.address.strip()
    model = backend.model.strip()
    if not NAME.fullmatch(name) or name.lower() in RESERVED_NAMES:
        raise InvalidInput(
            "backend_name_invalid",
            "A Backend's name starts with a letter and has letters, digits, `_` and `-` only,"
            " and is not `claude`.",
        )
    if not re.fullmatch(r"https?://[^\s/]+\S*", address):
        raise InvalidInput(
            "backend_address_invalid", "A Backend's address is a URL starting http:// or https://."
        )
    if not model:
        raise InvalidInput("backend_model_invalid", "A Backend needs a model.")
    if backend.context_size < 1:
        raise InvalidInput("backend_context_invalid", "The context size must be 1 or more.")
    return Backend(name, address.rstrip("/"), model, backend.context_size)


def _not_found(name: str) -> NotFound:
    return NotFound("backend_not_found", f"There is no Backend {name!r}.")


def _save(session: Session, backends: list[Backend]) -> None:
    _set(session, BACKENDS_KEY, json.dumps([asdict(b) for b in backends]))
    session.commit()


def _set(session: Session, key: str, value: str) -> None:
    setting = session.get(AppSetting, key)
    if setting is None:
        session.add(AppSetting(key=key, value=value))
    else:
        setting.value = value
        session.add(setting)
