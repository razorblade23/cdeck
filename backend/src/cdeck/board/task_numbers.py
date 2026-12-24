"""The numbers of Tasks, as a response gives them beside the ids.

A Task's `number` is what `T-42` means, and is unique within its Project. Its `id` is cdeck's own
key. They are never to be taken for each other: look a number up here, or in `task_lookup`.
"""

from collections.abc import Iterable
from typing import Any

from sqlalchemy.engine import Connection, Engine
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


def name(number: int | None) -> str:
    """How a text names the Task with this number: `T-42`."""
    return "a deleted Task" if number is None else f"T-{number}"


def name_of(db: Session, task_id: int) -> str:
    """How a text names the Task with this id."""
    return name(numbers_of(db, [task_id]).get(task_id))


def log_name(bind: Engine | Connection, task_id: int) -> str:
    """As `name_of`, for a log line: read in a session of its own, as the caller's may be what
    just failed, and never raising. Where there is no number to read, it says that it is an id.
    """
    try:
        with Session(bind) as db:
            number = numbers_of(db, [task_id]).get(task_id)
    except Exception:
        number = None
    return f"the Task with id {task_id}" if number is None else name(number)


# The types of the Steps whose output cdeck writes with Task ids in it: what an Agent gives as
# a Step's output is its own, whatever it calls its fields.
_STEPS_NAMING_TASKS = frozenset({"task", "delegate", "combine", "blockers"})


def stored_output(db: Session, step_type: str, output: Any) -> Any:
    """A Step's output as it is stored: with each Task's number beside its id, which the engine
    reads back.
    """
    return numbered(db, output) if step_type in _STEPS_NAMING_TASKS else output


def read_output(db: Session, step_type: str, output: Any) -> Any:
    """A Step's output as a prompt or a later Step reads it: Tasks by number only."""
    return _without_ids(numbered(db, output)) if step_type in _STEPS_NAMING_TASKS else output


def numbered(db: Session, data: Any) -> Any:
    """As `with_task_numbers`, but a number already held is kept, which names a Task also after it
    is deleted, and there is none at all for a Task that was gone before it was held.
    """
    return _filled(data, numbers_of(db, _named_ids(data)))


def _filled(data: Any, numbers: dict[int, int]) -> Any:
    if isinstance(data, list):
        return [_filled(item, numbers) for item in data]
    if not isinstance(data, dict):
        return data
    result: dict[Any, Any] = {}
    for key, value in data.items():
        result[key] = _filled(value, numbers)
        if str(key).endswith(_ID_KEY) and isinstance(value, int):
            number_key = key.removesuffix(_ID_KEY) + "task_number"
            number = data.get(number_key) or numbers.get(value)
            if number is not None:
                result[number_key] = number
    return result


def _without_ids(data: Any) -> Any:
    if isinstance(data, list):
        return [_without_ids(item) for item in data]
    if not isinstance(data, dict):
        return data
    return {
        key: _without_ids(value) for key, value in data.items() if not str(key).endswith(_ID_KEY)
    }
