"""What a Run and its Workflow say about a Step, free of `runs` and the step modules, so that
they all can import it at the top: the Step's definition, its newest Attempt, the Agent and the
limit it counts under, the values a text may name and the Track Gate's keys.
"""

from collections.abc import Callable, Collection
from typing import Any

from sqlalchemy import Subquery, func
from sqlmodel import Session, col, select

from cdeck.board import task_numbers
from cdeck.workflows import (
    branch_merging,
    files,
    findings,
    local_steps,
    merge_step,
    occupancy,
    rendering,
    repeating,
    task_text,
)
from cdeck.workflows.history import history
from cdeck.workflows.models import MERGE_STEP_TYPE, Attempt, Run, Step, live

# The key of the Gate cdeck adds to a Run whose Track change needs the user's go. A file's Step
# can't have a colon in its id, so no file's Step has this key.
TRACK_GATE_KEY = "cdeck:track"

# The Answers of the Track Gate: `go` changes the Track, `no` leaves it.
TRACK_GO, TRACK_NO = "go", "no"

# The key of the Gate cdeck adds to a Triage Run whose suggestion needs the user (ADR-0089), and
# its Answers.
SUGGESTION_GATE_KEY = "cdeck:suggestion"
SUGGESTION_ACCEPT, SUGGESTION_REFUSE = "accept", "refuse"


def is_cdecks_gate(key: str) -> bool:
    """Whether cdeck wrote the Gate with this key itself."""
    return key in (TRACK_GATE_KEY, SUGGESTION_GATE_KEY) or branch_merging.is_gate_key(key)


def latest_of_each_task(task_ids: Collection[int] | None = None) -> Subquery:
    """A subquery with a row for each Task that has had a Run: `id` is its latest Run, and `first`
    its first, whose order is the one the Desk and the Run summaries list the Tasks in. To join
    on, so that the earlier Runs are never loaded. `task_ids` narrows it to those Tasks.
    """
    query = select(func.max(Run.id).label("id"), func.min(Run.id).label("first"))
    if task_ids is not None:
        query = query.where(col(Run.task_id).in_(task_ids))
    return query.group_by(col(Run.task_id)).subquery()


def agent_of_step(run: Run, definition: dict[str, Any]) -> str:
    """The key of the Agent a step of the Run is run by: only an Agent step may name one."""
    if definition["type"] != "agent":
        return files.CLAUDE_CODE
    return files.agent_of(run.workflow, definition)


def step_definition(run: Run, step: Step) -> dict[str, Any]:
    """The Step's definition as recorded on its row, or, for a Step with none recorded, the one in
    the Run's copy of the Workflow.
    """
    return step.definition if step.definition is not None else definition_of(run, step.key)


def last_attempt(db: Session, step_id: int) -> Attempt | None:
    """The newest Attempt of a Step, or None where it has had none."""
    query = select(Attempt).where(Attempt.step_id == step_id).order_by(col(Attempt.number).desc())
    return db.exec(query).first()


def definition_of(run: Run, key: str) -> dict[str, Any]:
    """The Step of the Run's copy of the Workflow with this id."""
    return next(step for step in files.walk(run.workflow["steps"]) if step["id"] == key)


def attempt_definition(run: Run, step: Step) -> dict[str, Any]:
    """The Step as its Attempts are carried out: its definition in the Run's copy of the Workflow,
    or for a Combine step the Agent step its `resolve` stands for (ADR-0038), and for a Merge step
    the one its `resolve` stands for while a round of resolving is held (ADR-0068), else its
    `fix_checks` (ADR-0048).
    """
    if branch_merging.agent_is_for_conflicts(step):
        # the Agent that resolves the Conflicts of its merges
        return branch_merging.agent_definition(run, step)
    definition = definition_of(run, step.key)
    if step.type == MERGE_STEP_TYPE:
        if "resolve" in definition and (
            branch_merging.holds_branch(step) or "fix_checks" not in definition
        ):
            return branch_merging.agent_definition(run, step)
        return merge_step.agent_definition(definition)  # fixing failed checks
    return definition


def values_of(
    db: Session,
    run: Run,
    steps: list[Step],
    context: Callable[[str], str] | None = None,
    categories: Collection[str] | None = None,
) -> rendering.Values:
    """What `{{ ... }}` may name: the Task's text (as `task` and `issue`), the Task's title,
    what earlier Steps gave, which for a Gate is its `answer` and `note`, and, where there is a
    `context`, the local context names it works out when a text first names one. `categories`,
    a step's `notes`, narrows the Notes in the Task's text.
    """
    values: dict[str, Any] = {"task.title": run.task_title}
    values["task"] = values["issue"] = task_text.held(db, run, categories)
    values.update(repeating.pending_values(run.workflow["steps"]))
    # In the order the Steps were recorded, so a later Pass's output replaces an earlier one's.
    for step in live(steps):
        for name, value in task_numbers.read_output(db, step.type, step.output or {}).items():
            values[f"{step.key}.{name}"] = value
    for one in findings.of_run(db, run):
        values[f"{one.key}.{one.field}"] = findings.FindingsList(one.findings)
    if context is None:
        # A Gate's message and a Guard's have no other local context, but `{{ history }}` needs
        # only the database, and is valid in any text.
        return rendering.Values(values, lambda _: history(db, run), ("history",))
    return rendering.Values(values, context)


def matching_field(named: dict[str, list[str]] | None, output: Any) -> str | None:
    """The field of the output that has one of the values `named` gives for it, or None. It is how
    a step's `fails_on` and its `ask.when` are matched: values as text, as a Condition matches its
    cases.
    """
    if not named or not isinstance(output, dict):
        return None
    for field, values in named.items():
        if field in output and rendering.as_text(output[field]) in values:
            return field
    return None


def changes_files_of(definition: dict[str, Any]) -> bool:
    """Whether the Step may change files: an Agent step does unless it says not, and a Model step,
    which has no tools, never does.
    """
    return occupancy.changes_files(definition)


def limit_of(definition: dict[str, Any]) -> str:
    """The limit a step counts under, `local` (the cap on local Attempts), `changing` (the Agent
    step limit) or `read_only` (the Read-only step limit). `definition` is as the step is carried
    out, so that a Model step falling back to Claude counts there.
    """
    if local_steps.names_backend(definition):
        return "local"
    return "changing" if changes_files_of(definition) else "read_only"


def task_named(db: Session, run: Run) -> str:
    """How a message names the Task of a Child Run: `T-<number>`, or `Issue #<number>`."""
    if run.issue_number is not None:
        return f"Issue #{run.issue_number}"
    return task_numbers.name_of(db, run.task_id)


def next_definition(
    definitions: list[dict[str, Any]], recorded: list[Step]
) -> dict[str, Any] | None:
    """The first Step not yet recorded, going into the branch each Condition took, so that a Run
    carries on with what follows the Condition once the branch is done.
    """
    by_key = {step.key: step for step in live(recorded)}
    for definition in definitions:
        step = by_key.get(definition["id"])
        if step is None:
            return definition
        if definition["type"] == repeating.TYPE and step.state == "running":
            # Within the Pass it is in: the Run carries on with what follows once it has ended.
            return next_definition(definition["steps"], repeating.in_pass(step, recorded))
        if definition["type"] == "condition" and step.state == "succeeded":
            if step.took_otherwise:
                branch = definition["otherwise"]
            else:
                branch = next(
                    b for c, b in definition["cases"].items() if rendering.as_text(c) == step.branch
                )
            if (found := next_definition(branch, recorded)) is not None:
                return found
    return None
