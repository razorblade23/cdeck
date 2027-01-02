"""The outline of a Workflow's Steps, which the Dispatch sheet and the Run page both show."""

from typing import Any

from pydantic import BaseModel

from cdeck.workflows.step_children import child_lists
from cdeck.workflows.step_sentences import repeat_phrase


class OutlineBranch(BaseModel):
    name: str
    steps: list["OutlineStep"]


class OutlineStep(BaseModel):
    key: str
    type: str
    detail: str | None  # what the Step is about, in a few words
    branches: list[OutlineBranch]  # a Condition's, in file order, then `otherwise`


def _detail(step: dict[str, Any]) -> str | None:
    match step["type"]:
        case "agent":
            return step.get("skill")
        case "model":
            return step.get("model")
        case "condition":
            return step["value"]
        case "repeat":
            return repeat_phrase(step)
        case "gate" | "notify":
            return step["message"]
        case "issue":
            changes = [f"+{label}" for label in step.get("add", [])]
            changes += [f"-{label}" for label in step.get("remove", [])]
            if "comment" in step:
                changes.append("comment")
            return " ".join(changes) or None
        case "task":
            changes = [f"+{label}" for label in step.get("add", [])]
            changes += [f"-{label}" for label in step.get("remove", [])]
            if "note" in step:
                changes.append("note")
            return " ".join(changes) or None
        case "merge":
            return "merges the Task's branch if the Project and the Task's Track let it"
        case "resolve":
            return "resolves the Conflict with the default branch, and merges nothing"
    return None


def outline(steps: list[dict[str, Any]]) -> list[OutlineStep]:
    found = []
    for step in steps:
        branches = [
            OutlineBranch(name=str(inside[-1]), steps=outline(inner))
            for inside, inner in child_lists(step)
        ]
        found.append(
            OutlineStep(key=step["id"], type=step["type"], detail=_detail(step), branches=branches)
        )
    return found
