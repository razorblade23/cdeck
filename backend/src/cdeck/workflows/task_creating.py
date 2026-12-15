"""A Task step that creates an approved list as Child Tasks of the Run's Task (ADR-0036).

The list is checked whole before anything is written, and everything is then written in the
caller's transaction, so nothing is left part-way. The Tasks are Local Tasks, in Later under the
Run's Task, with the Labels the file names as cdeck's own from the Run, and each is Blocked by every
earlier item its `blocked_by` names. The rules of `task_tree` and `blockers` apply as to any Task.
A repeat of the step, after a restart, finds what an earlier try made by Run, step and place in the
list, and writes only what is missing.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session

from cdeck.board import blockers, labels, task_tree
from cdeck.board.errors import DomainError
from cdeck.board.models import Task
from cdeck.workflows import created_tasks

DEFAULT_MAX = 8
AGENT = "cdeck"


class BadItems(Exception):
    """The list can't be created from: `reason` is a code, as a step's failure has."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Item:
    title: str
    body: str
    blocked_by: tuple[int, ...]  # the places of earlier items, in the order they were named


def plan(create: dict[str, Any], values: dict[str, Any]) -> list[Item]:
    """The items of the list, checked: no longer than `max`, each with a text title and body and
    with `blocked_by` an index or a list of indexes of earlier items.
    """
    listed = values.get(create["from"])
    if not isinstance(listed, list):
        raise BadItems("list_invalid", f"{create['from']!r} is not a list.")
    limit = create.get("max", DEFAULT_MAX)
    if len(listed) > limit:
        raise BadItems("list_too_long", f"It has {len(listed)} items and the limit is {limit}.")
    items: list[Item] = []
    for position, item in enumerate(listed, 1):
        title = item.get("title") if isinstance(item, dict) else None
        body = item.get("body", "") if isinstance(item, dict) else None
        if not isinstance(title, str) or not isinstance(body, str):
            raise BadItems("list_invalid", f"Item {position} has no text `title` and `body`.")
        title = " ".join(title.split())
        if not title:
            raise BadItems("list_invalid", f"Item {position} has no title.")
        items.append(Item(title, body, _blockers_of(item, position)))
    return items


def _blockers_of(item: dict[str, Any], position: int) -> tuple[int, ...]:
    given = item.get("blocked_by")
    if given is None:
        return ()
    names = given if isinstance(given, list) else [given]
    found: list[int] = []
    for name in names:
        if not isinstance(name, int) or isinstance(name, bool) or not 0 <= name < position - 1:
            raise BadItems(
                "list_invalid",
                f"Item {position} is blocked by something other than an earlier item.",
            )
        if name not in found:
            found.append(name)
    return tuple(found)


def single_blockers(items: list[Item]) -> list[tuple[str, str, int | None]]:
    """The items as a Delegate step begins Child Runs on them: a Child Run starts from one
    blocker only, so an item with several is refused, before anything begins.
    """
    found = []
    for position, item in enumerate(items, 1):
        if len(item.blocked_by) > 1:
            raise BadItems(
                "blockers_unsupported",
                f"Item {position} has {len(item.blocked_by)} blockers, and a Child Run can start "
                "from one blocker only.",
            )
        found.append((item.title, item.body, item.blocked_by[0] if item.blocked_by else None))
    return found


def write(
    db: Session, run_id: int, task: Task, step_key: str, create: dict[str, Any], items: list[Item]
) -> list[dict[str, int]]:
    """Create each item that the step has not made yet as a Child Task of `task`, in list order,
    with the Labels and blockers, and return `[{index, task_id}]` for every item. Raises
    `BadItems` if a rule of the board refuses one. The savepoint leaves nothing of the step behind
    then; the caller commits.
    """
    assert task.id is not None
    names = create.get("add", [])
    try:
        with db.begin_nested():
            task_tree.check_parent(db, task.project_id, None, task.id, open_task=True)
            made = created_tasks.found(db, run_id, step_key)
            ids: list[int] = []
            for index, item in enumerate(items):
                known = made.get(index)
                if known is not None and db.get(Task, known) is not None:
                    child_id = known
                else:
                    child_id = _create(db, task, item).id
                    assert child_id is not None
                    created_tasks.forget_item(db, run_id, step_key, index)
                    created_tasks.record(db, run_id, step_key, index, child_id)
                ids.append(child_id)
                for name in names:
                    labels.put_label(db, child_id, name, "cdeck", run_id)
                _block(db, task, child_id, [ids[i] for i in item.blocked_by])
            db.flush()
    except DomainError as error:
        raise BadItems(error.reason, error.message) from error
    return [{"index": index, "task_id": child_id} for index, child_id in enumerate(ids)]


def _create(db: Session, task: Task, item: Item) -> Task:
    from cdeck.board import (
        tasks,
    )  # here: `board.tasks` imports `workflows.runs`, which imports this

    assert task.id is not None
    return tasks.add_task(
        db,
        task.project_id,
        item.title,
        item.body or None,
        "later",
        agent_name=AGENT,
        parent_id=task.id,
    )


def _block(db: Session, task: Task, child_id: int, blocker_ids: list[int]) -> None:
    held = {b.id for b in blockers.Blockers.load(db, [task.project_id]).blockers_of(child_id)}
    new = [b for b in blocker_ids if b not in held]
    for blocker_id in blockers.check_new_blockers(db, task.project_id, task.id, new):
        blockers.put_blocker(db, child_id, blocker_id)
