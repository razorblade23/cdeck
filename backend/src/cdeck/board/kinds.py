"""The Kinds (ADR-0061): one list for all Projects, kept in cdeck's settings. What Triage says a
Task is, `technical` or `human` or one you add, each with a name and a description. The two
built-in ones can't be removed or renamed, and only their descriptions can be changed.

The list is one AppSetting, read as a whole. Without the setting it is the two built-in Kinds as
shipped.
"""

import json
from dataclasses import asdict, dataclass

from sqlmodel import Session, col, select

from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import AppSetting, Project, Task
from cdeck.board.tracks import MAX_DESCRIPTION, MAX_NAME, MAX_NAMED, NAME, RESERVED_NAMES
from cdeck.db import lock_out_other_changes

KINDS_KEY = "kinds"  # its key among the AppSettings
BUILT_IN = ("technical", "human")
# What each built-in Kind is for until you write your own description.
DEFAULT_DESCRIPTIONS = {
    "technical": "Work an Agent can do: a fix, a feature, a refactor.",
    "human": "Work for you, not an Agent.",
}


@dataclass(frozen=True)
class KindEntry:
    name: str
    description: str

    @property
    def built_in(self) -> bool:
        return self.name in BUILT_IN


def _default() -> list[KindEntry]:
    return [KindEntry(name, DEFAULT_DESCRIPTIONS[name]) for name in BUILT_IN]


def list_kinds(session: Session) -> list[KindEntry]:
    """Every Kind: the built-in ones first, then those you added, in the order added."""
    setting = session.get(AppSetting, KINDS_KEY)
    if setting is None or not setting.value:
        return _default()
    found = []
    for item in json.loads(setting.value):
        description = item.get("description") or DEFAULT_DESCRIPTIONS.get(item["name"], "")
        found.append(KindEntry(item["name"], description))
    return _arranged(found)


def kind_names(session: Session) -> tuple[str, ...]:
    return tuple(kind.name for kind in list_kinds(session))


def offered_text(kinds: list[KindEntry]) -> str:
    """What `{{ kinds }}` stands for: one `name: description` line per Kind."""
    return "\n".join(f"{kind.name}: {kind.description}" for kind in kinds)


def users_of(session: Session, name: str) -> list[str]:
    """What still uses the Kind, each as a short name for the refusal: a Task whose Assessment has
    it, `T-12` (in Done and in archived Projects too), and a Track of a Project's rules that names
    it.
    """
    tasks = session.exec(select(Task.id).where(Task.kind == name).order_by(col(Task.id))).all()
    users = [f"T-{task_id}" for task_id in tasks]
    for project in session.exec(select(Project).order_by(col(Project.id))):
        users += [
            f"the {rule.name} Track of {project.name}"
            for rule in project.track_rules
            if rule.kinds is not None and name in rule.kinds
        ]
    return users


def add_kind(session: Session, kind: KindEntry) -> KindEntry:
    """Add a Kind. Raises InvalidInput for a name or description that can't be accepted."""
    name = kind.name.strip().lower()
    _check_name(name)
    kind = KindEntry(name, _checked_description(kind.description))
    lock_out_other_changes(session)
    found = list_kinds(session)
    if any(k.name == name for k in found):
        raise InvalidInput("kind_name_taken", f"There is a Kind called {name} already.")
    _save(session, [*found, kind])
    session.commit()
    return kind


def edit_kind(session: Session, name: str, description: str) -> KindEntry:
    """Change a Kind's description. Raises NotFound."""
    description = _checked_description(description)
    lock_out_other_changes(session)
    found = list_kinds(session)
    _find(found, name)
    kind = KindEntry(name, description)
    _save(session, [kind if k.name == name else k for k in found])
    session.commit()
    return kind


def remove_kind(session: Session, name: str) -> None:
    """Remove an added Kind. Refused while anything uses it. Raises NotFound."""
    lock_out_other_changes(session)
    found = list_kinds(session)
    kind = _find(found, name)
    if kind.built_in:
        raise RuleViolation("kind_built_in", f"The {name} Kind is built in, so it stays.")
    users = users_of(session, name)
    if users:
        raise RuleViolation("kind_in_use", _in_use_message(users))
    _save(session, [k for k in found if k.name != name])
    session.commit()


def _in_use_message(users: list[str]) -> str:
    shown = users[:MAX_NAMED]
    more = len(users) - len(shown)
    listed = (
        f"{', '.join(shown)} and {more} more"
        if more
        else (shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}")
    )
    verb = "uses" if len(users) == 1 else "use"
    them = "it" if len(users) == 1 else "them"
    return f"Can't remove it: {listed} {verb} this Kind. Change {them} first."


def _check_name(name: str) -> None:
    if not NAME.fullmatch(name) or len(name) > MAX_NAME:
        raise InvalidInput(
            "kind_name_invalid",
            f"A Kind's name has lowercase letters, digits and hyphens, starts with a letter and "
            f"has at most {MAX_NAME} characters.",
        )
    if name in RESERVED_NAMES:
        raise InvalidInput("kind_name_invalid", f"{name} can't be a Kind's name.")


def _checked_description(description: str) -> str:
    description = " ".join(description.split())  # `{{ kinds }}` gives each Kind one line
    if not description:
        raise InvalidInput("kind_description_empty", "Say what the Kind is for.")
    if len(description) > MAX_DESCRIPTION:
        raise InvalidInput(
            "kind_description_too_long",
            f"What a Kind is for has at most {MAX_DESCRIPTION} characters.",
        )
    return description


def _find(found: list[KindEntry], name: str) -> KindEntry:
    kind = next((k for k in found if k.name == name), None)
    if kind is None:
        raise NotFound("kind_not_found", f"There is no Kind {name}.")
    return kind


def _arranged(found: list[KindEntry]) -> list[KindEntry]:
    """The built-in Kinds first, then the added ones as they stand."""
    built_in = [next((k for k in found if k.name == n), None) for n in BUILT_IN]
    return [k for k in built_in if k is not None] + [k for k in found if not k.built_in]


def _save(session: Session, found: list[KindEntry]) -> None:
    items = []
    for kind in found:
        item = asdict(kind)
        if DEFAULT_DESCRIPTIONS.get(kind.name) == kind.description:
            item["description"] = None  # as shipped, so that a better default reaches it
        items.append(item)
    setting = session.get(AppSetting, KINDS_KEY)
    value = json.dumps(items)
    if setting is None:
        session.add(AppSetting(key=KINDS_KEY, value=value))
    else:
        setting.value = value
        session.add(setting)
