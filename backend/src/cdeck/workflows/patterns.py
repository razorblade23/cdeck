"""The Patterns cdeck ships: a few Steps that go together, already wired to one another.

Adding a Pattern to a file is the editor's work. It gives the Steps ids the file doesn't
use and rewrites each wired field to them. A Pattern's `steps` leave out the required fields
it lists under `empty`, so the file is not valid until they are filled in.
"""

from typing import Any

from pydantic import BaseModel


class Wire(BaseModel):
    """A field of a Step that names another Step of the Pattern: `to` is that Step's id, and the
    field holds `to` followed by `suffix` (a Condition's value is `<gate>.answer`).
    """

    step: str
    field: str
    to: str
    suffix: str = ""


class EmptyField(BaseModel):
    """A required field the Pattern leaves out. A dotted `field` is a path into the Step."""

    step: str
    field: str


class Pattern(BaseModel):
    id: str
    name: str
    sentence: str
    steps: list[dict[str, Any]]
    wired: list[Wire]
    empty: list[EmptyField]


_PATTERNS = [
    Pattern(
        id="ask-me-first",
        name="Ask me first",
        sentence="A Gate that asks you, and a Condition that goes on from the Answer you give.",
        steps=[
            {"id": "ask", "type": "gate"},
            {"id": "by_answer", "type": "condition", "value": "ask.answer"},
        ],
        wired=[Wire(step="by_answer", field="value", to="ask", suffix=".answer")],
        empty=[
            EmptyField(step="ask", field="message"),
            EmptyField(step="ask", field="answers"),
            EmptyField(step="by_answer", field="cases"),
            EmptyField(step="by_answer", field="otherwise"),
        ],
    ),
    Pattern(
        id="agent-then-my-review",
        name="Agent, then my review",
        sentence="An Agent step does the work, then a Gate waits for you to look at it.",
        steps=[
            {"id": "work", "type": "agent"},
            {"id": "review", "type": "gate"},
        ],
        wired=[],
        empty=[
            EmptyField(step="work", field="prompt"),
            EmptyField(step="review", field="message"),
            EmptyField(step="review", field="answers"),
        ],
    ),
    Pattern(
        id="split-into-child-tasks",
        name="Split into Child Tasks",
        sentence=(
            "A Task step creates Child Tasks, a Delegate begins a Child Run on each, "
            "a Join waits for them and a Combine gathers their work."
        ),
        steps=[
            {"id": "create_tasks", "type": "task", "create": {}},
            {"id": "fan_out", "type": "delegate"},
            {"id": "wait", "type": "join", "delegate": "fan_out"},
            {"id": "combine_all", "type": "combine", "join": "wait"},
        ],
        wired=[
            Wire(step="wait", field="delegate", to="fan_out"),
            Wire(step="combine_all", field="join", to="wait"),
        ],
        empty=[
            EmptyField(step="create_tasks", field="create.from"),
            EmptyField(step="fan_out", field="tasks"),
            EmptyField(step="fan_out", field="workflow"),
            EmptyField(step="fan_out", field="approved_by"),
        ],
    ),
    Pattern(
        id="merge-when-clean",
        name="Merge when clean",
        sentence=(
            "A Condition on a review's verdict that Merges the Task's branch "
            "when the verdict is clean."
        ),
        steps=[
            {
                "id": "if_clean",
                "type": "condition",
                "cases": {"clean": [{"id": "merge_it", "type": "merge"}]},
                "otherwise": [],
            },
        ],
        wired=[],
        empty=[EmptyField(step="if_clean", field="value")],
    ),
]


def patterns() -> list[Pattern]:
    return [pattern.model_copy(deep=True) for pattern in _PATTERNS]
