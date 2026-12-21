"""The outline of a Workflow's Steps, which the Dispatch sheet and the Run page both show."""

from typing import Any

from pydantic import BaseModel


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
            return f"until {step['until']['value']}, at most {step['max']} times"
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
            return "merges the Task's branch if the Project lets Runs merge"
    return None


def outline(steps: list[dict[str, Any]]) -> list[OutlineStep]:
    found = []
    for step in steps:
        branches = []
        if step["type"] == "condition":
            branches = [
                OutlineBranch(name=name, steps=outline(inner))
                for name, inner in (*step["cases"].items(), ("otherwise", step["otherwise"]))
            ]
        if step["type"] == "repeat":
            branches = [OutlineBranch(name="steps", steps=outline(step["steps"]))]
        found.append(
            OutlineStep(key=step["id"], type=step["type"], detail=_detail(step), branches=branches)
        )
    return found
