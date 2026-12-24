"""What `--json` prints: Tasks are named by number only, since an Agent would write an id as
`T-<id>`, which names another Task.
"""

from typing import Any

# An id and the number that the API gives beside it.
_PAIRS = (("task_id", "task_number"), ("parent_id", "parent_number"))
_PAIRS += (("dropped_blocker_id", "dropped_blocker_number"),)


def without_task_ids(value: Any) -> Any:
    """A copy without any key holding a Task id beside its number, at any depth. For what names
    Tasks by `..._task_id`: Notes, Runs and Step outputs.
    """
    if isinstance(value, list):
        return [without_task_ids(item) for item in value]
    if not isinstance(value, dict):
        return value
    ids = {
        key
        for key in value
        for id_end, number_end in _PAIRS
        if key.endswith(id_end) and key.removesuffix(id_end) + number_end in value
    }
    return {key: without_task_ids(item) for key, item in value.items() if key not in ids}


def task_json(task: dict[str, Any]) -> dict[str, Any]:
    """A Task as the API gives it, without its id or that of any Task it names."""
    shown = _drop(task, "id", "parent_id", "ancestor_ids", "blocked_child_ids", "freed_by_wontfix")
    for key in ("ancestors", "children", "blocked_by", "blocks"):
        if key in shown:
            shown[key] = [_drop(other, "id", "parent_id") for other in shown[key]]
    return without_task_ids(shown)


def run_json(run: dict[str, Any]) -> dict[str, Any]:
    """A Run, of either shape, without the id of any Task."""
    shown = dict(run)
    if "held_by" in shown:
        shown["held_by"] = [_drop(task, "id") for task in shown["held_by"]]
    return without_task_ids(shown)


def _drop(value: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: item for key, item in value.items() if key not in keys}
