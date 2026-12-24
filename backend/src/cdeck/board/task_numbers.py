"""The numbers of Tasks, as a response gives them beside the ids.

A Task's `number` is what `T-42` means, and is unique within its Project. Its `id` is cdeck's own
key. They are never to be taken for each other: look a number up here, or in `task_lookup`.
"""

from collections.abc import Iterable
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Task

# A key of a payload that holds a Task id: `task_id`, `holding_task_id` and the like.
_ID_KEY = "task_id"


def numbers_of(db: Session, task_ids: Iterable[int | None]) -> dict[int, int]:
    """The number of each of these Tasks, by id, in one read. A Task that is gone has none."""
    ids = {task_id for task_id in task_ids if task_id is not None}
    if not ids:
        return {}
    return dict(db.exec(select(Task.id, Task.number).where(col(Task.id).in_(ids))).all())


def name_of(db: Session, task_id: int) -> str:
    """How a message names the Task: `T-<number>`, never by its id. A Task that is gone has no
    number left to give.
    """
    number = numbers_of(db, [task_id]).get(task_id)
    return "a deleted Task" if number is None else f"T-{number}"


def _named_ids(data: Any) -> Iterable[int]:
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).endswith(_ID_KEY) and isinstance(value, int):
                yield value
            else:
                yield from _named_ids(value)
    elif isinstance(data, list):
        for item in data:
            yield from _named_ids(item)


def _beside(data: Any, numbers: dict[int, int]) -> Any:
    if isinstance(data, list):
        return [_beside(item, numbers) for item in data]
    if not isinstance(data, dict):
        return data
    result = {}
    for key, value in data.items():
        result[key] = _beside(value, numbers)
        if str(key).endswith(_ID_KEY) and (value is None or isinstance(value, int)):
            result[key.removesuffix(_ID_KEY) + "task_number"] = numbers.get(value)
    return result


def has_task_ids(data: Any) -> bool:
    """Whether the payload names a Task by id anywhere."""
    return next(iter(_named_ids(data)), None) is not None


def with_task_numbers(db: Session, data: Any) -> Any:
    """A copy of a free-form payload, such as a refusal's data or a Step's output, with each
    `..._task_id` key at any depth joined by its `..._task_number`. None for a Task that is gone.
    """
    return _beside(data, numbers_of(db, _named_ids(data)))
