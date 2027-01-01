"""Delegate steps and Join steps (ADR-0024): beginning a Child Run on each Task a creating step
made, and carrying a Run on once they have ended.

Free functions that take the `RunContext`, as in `run_children`.
"""

import copy
import json
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import merge_progress, task_numbers, track_workflow
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.board.workflow_listing import unusable_reason
from cdeck.workflows import (
    admission,
    describing,
    files,
    moved_issue_keys,
    occupancy,
    overruling,
    run_blockers,
    run_children,
    task_creating,
    task_text,
)
from cdeck.workflows.models import ATTEMPT_STEP_TYPES, Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps, RunContext
from cdeck.workflows.run_lookup import definition_of, is_cdecks_gate, values_of
from cdeck.workflows.step_kinds import AtJoin, KindBase, LookedAtKind, Progress


def carry_out_delegate_step(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """Begin a Child Run on each Task the creating step made, then carry the Run on, or fail
    the step. Whether anything changed.

    The Answer at the Gate the step names is the Approval of every Child Run. Nothing begins
    unless every Child Run can, so a Retry of a failed step begins them all, once.
    """
    definition = definition_of(run, step.key)
    look = ctx.begin_look(step)  # a Retry since makes this look stale
    failure: tuple[str, str | None] | None = None
    plan: _Delegation | None = None
    try:
        plan = _plan_delegation(ctx, db, run, definition)
    except _BadDelegation as error:
        failure = (error.reason, str(error))
    if not ctx.relock(db, run, step, look):
        return False
    if failure is None:
        try:  # as the database is now, which a request may have changed meanwhile
            plan = _plan_delegation(ctx, db, run, definition)
        except _BadDelegation as error:
            failure = (error.reason, str(error))
    child_ids: list[int] = []
    if failure is not None:
        ctx.fail(run, step, *failure)
    else:
        assert plan is not None
        child_ids = _begin_child_runs(ctx, db, run, step, plan)
        output = {
            "runs": [
                {"index": c.index, "task_id": c.task_id, "run_id": child_ids[n]}
                for n, c in enumerate(plan.children)
            ]
        }
        ctx.succeed(db, run, step, output)
    ctx.commit(db)
    for child_id in child_ids:  # one that waited only for its Worktree can start now
        admission.try_to_start(ctx, db, child_id)
    return True


def carry_out_join_step(ctx: RunContext, db: Session, run: Run) -> bool:
    """Carry on a Run At a Join once every Child Run of the Delegate step it names is
    Completed or Cancelled. Whether anything changed.
    """
    step = db.exec(
        select(Step).where(Step.run_id == run.id, Step.type == JOIN.type, Step.state == "running")
    ).first()
    return step is not None and JOIN.look(ctx, db, run, step)


def _carry_out_join(ctx: RunContext, db: Session, run: Run, step: Step) -> bool:
    """The look at a Join step, as `JOIN.look` does it.

    A Failed Child Run holds the Join until it is Retried, and an Asking one keeps it waiting.
    """
    if not _children_have_ended(ctx, db, run, step):
        return False
    ctx.lock(db)
    db.refresh(run)
    db.refresh(step)
    # As the database is now: a Retry may have begun a Child Run again meanwhile.
    if run.state != "at_join" or step.state != "running":
        return False
    children = _children_of(ctx, db, run, definition_of(run, step.key)["delegate"])
    if any(c is not None and c.state not in _ENDED_RUN_STATES for c in children):
        return False
    # A Child Run whose Task was deleted is gone, and counts as Cancelled.
    cancelled = any(c is None or c.state == "cancelled" for c in children)
    output = {
        "outcome": "some_cancelled" if cancelled else "completed",
        "summaries": [
            summary for c in children if c is not None and (summary := summary_of(db, c))
        ],
    }
    ctx.succeed(db, run, step, output)
    ctx.commit(db)
    return True


def _children_have_ended(ctx: RunContext, db: Session, run: Run, step: Step) -> bool:

    children = _children_of(ctx, db, run, definition_of(run, step.key)["delegate"])
    return all(c is None or c.state in _ENDED_RUN_STATES for c in children)


def _children_of(ctx: RunContext, db: Session, run: Run, delegate_key: str) -> list[Run | None]:
    """The Child Runs a Delegate step began, in the order of its list; None for one that is
    gone, as the Run's id is given out again and may now be another's.
    """
    return [child for _, child in listed_children(ctx, db, run, delegate_key)]


def listed_children(
    ctx: RunContext, db: Session, run: Run, delegate_key: str
) -> list[tuple[int, Run | None]]:
    """`_children_of`, each with its place in the list the Child Tasks were made from."""
    step = db.exec(select(Step).where(Step.run_id == run.id, Step.key == delegate_key)).one()
    found: list[tuple[int, Run | None]] = []
    for began in (step.output or {}).get("runs", []):
        child = db.get(Run, began["run_id"])
        ours = (
            child is not None
            and child.parent_run_id == run.id
            and child.parent_step_key == delegate_key
        )
        found.append((began["index"], child if ours else None))
    return found


def _plan_delegation(
    ctx: AgentSteps, db: Session, run: Run, definition: dict[str, Any]
) -> "_Delegation":
    """What the Delegate step is to begin, as the database has it now, with everything that
    can be checked without GitHub checked. Raises `_BadDelegation` where a Child Run can't be
    begun, naming why.
    """

    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    own = run_children.approved_children(definition)  # Run children holds its own list
    gate: Step | None = None
    if own is not None:
        listed = [{"index": c.index, "task_id": c.task_id} for c in own]
        items = [(c.title, c.body, c.blockers) for c in own]
    else:
        by_key = {s.key: s for s in steps if s.state == "succeeded"}
        creating, gate = by_key.get(definition["tasks"]), by_key.get(definition["approved_by"])
        listed = (creating.output or {}).get("items") if creating else None
        if creating is None or gate is None or not isinstance(listed, list):
            raise _BadDelegation("children_not_listed", "No Task was created by that step.")
        creating_definition = definition_of(run, creating.key)
        if (moved := moved_issue_keys.explanation(creating_definition)) is not None:
            raise _BadDelegation("issue_step_moved", moved)
        try:
            items = [
                (item.title, item.body, item.blocked_by)
                for item in task_creating.plan(
                    creating_definition["create"], values_of(db, run, steps)
                )
            ]
        except task_creating.BadItems as error:
            raise _BadDelegation(error.reason, str(error)) from error
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    name = definition["workflow"]
    context = ctx.validation_context(db)
    if (held_document := definition.get("workflow_document")) is not None:
        # Run children holds the Workflow as it was when you confirmed.
        workflow = files.check(name, json.dumps(held_document), context)
    else:
        workflow = files.read(name, context)
    if workflow is None:
        raise _BadDelegation("child_workflow_unusable", f"There is no Workflow {name!r}.")
    if workflow.error is not None:
        raise _BadDelegation(
            "child_workflow_unusable", f"Workflow {name!r} is not valid: {workflow.error}"
        )
    if not workflow.names_project(project.name):
        raise _BadDelegation(
            "child_workflow_unusable",
            f"Workflow {name!r} does not name Project {project.name!r}.",
        )
    assert workflow.document is not None
    if files.has_delegate_step(workflow.document):
        raise _BadDelegation(
            "child_workflow_unusable",
            f"Workflow {name!r} has a Delegate step, and a Child Run may not delegate.",
        )
    if files.declares_assessment(workflow.document):
        raise _BadDelegation(
            "child_workflow_unusable",
            f"Workflow {name!r} declares `assess`, and a Child Run may not change its Task's "
            "Assessment.",
        )
    busy = occupancy.unfinished_task_ids(db)
    children = []
    for made in listed:
        index = made["index"]
        child_task = db.get(Task, made["task_id"])
        number = child_task.number if child_task else made.get("task_number")
        name = task_numbers.name(number)
        if (
            child_task is None
            or child_task.project_id != project.id
            or (own is None and child_task.issue_number is not None)
            or child_task.parent_id != run.task_id
        ):
            raise _BadDelegation(
                "child_task_unavailable", f"{name} is not a Child Task of this Run's Task."
            )
        if child_task.column == "done" or child_task.id in busy:
            raise _BadDelegation(
                "child_task_unavailable",
                f"{name} is in Done or already has an unfinished Run.",
            )
        if merge_progress.run_refusal(db, child_task.id) is not None:
            raise _BadDelegation("child_task_unavailable", f"{name} is being merged.")
        if (reason := unusable_reason(workflow, child_task, project)) is not None:
            raise _BadDelegation("child_workflow_unusable", f"For {name}: {reason}")
        title, body, blocked_by = items[index]
        held = own[index].held if own is not None else None
        children.append(_ChildPlan(index, child_task.id, title, body, blocked_by, held))
    placed = {child.index for child in children}
    for child in children:
        if any(blocker not in placed for blocker in child.blockers):
            raise _BadDelegation(
                "child_task_unavailable",
                f"{task_numbers.name_of(db, child.task_id)} builds on an item that was not made.",
            )
    return _Delegation(workflow, gate, children)


def _begin_child_runs(
    ctx: AgentSteps, db: Session, run: Run, step: Step, plan: "_Delegation"
) -> list[int]:
    """Begin one Child Run for each child of the plan, in list order, each holding the text
    cdeck wrote and the Answer at the Gate. Returns their ids.
    """
    assert plan.workflow.document is not None
    if plan.gate is not None:
        approval_fields = {
            "approved_by_gate": plan.gate.key,
            "approved_answer": (plan.gate.output or {}).get("answer"),
            "approved_at": plan.gate.finished_at,
        }
    else:  # Run children: the confirmation that began the Parent Run
        approval_fields = {
            "approved_by_gate": run_children.APPROVED_BY,
            "approved_answer": run_children.APPROVED_ANSWER,
            "approved_at": run.created_at,
        }
    blocker_resolve = _blocker_resolve(run, step)
    ids = []
    begun: dict[int, int] = {}  # each Child Run's id, by its place in the list
    for child in plan.children:
        task = get_task(db, child.task_id)
        # What was approved at the Gate is the title and body, and no Notes: any Note the Task
        # has since was not read at that Answer. Run children holds the Notes it showed.
        text = child.held or {
            **task_text.approved_fields(child.title, child.body),
            "task_notes": [],
        }
        started = Run(
            task_id=task.id,
            workflow_id=plan.workflow.id,
            workflow_name=plan.workflow.name,
            workflow=plan.workflow.document,
            **text,
            parent_run_id=run.id,
            parent_step_key=step.key,
            blocker_resolve=copy.deepcopy(blocker_resolve),
            model=run.model,  # a Child Run runs with the model its parent was given
            model_agent=run.model_agent,
            **track_workflow.run_fields(task, get_project(db, task.project_id)),
            **approval_fields,
        )
        db.add(started)
        db.flush()
        assert started.id is not None
        run_blockers.set_blockers(db, started, [begun[place] for place in child.blockers])
        ids.append(started.id)
        begun[child.index] = started.id
        ctx.begin_next(db, started, task)
    return ids


def _blocker_resolve(run: Run, step: Step) -> dict[str, Any] | None:
    """The `resolve` of the Delegate step as the Parent Run holds it, with the Grants it names as
    its Workflow defines them now, for each Child Run to keep; None where the step has none.
    """

    block = definition_of(run, step.key).get("resolve")
    if block is None:
        return None
    grants = run.workflow.get("grants", {})
    return copy.deepcopy(
        {"resolve": block, "grants": {n: grants[n] for n in block.get("grants", []) if n in grants}}
    )


# What a Child Run has come to when a Join stops waiting for it.
_ENDED_RUN_STATES = ("completed", "cancelled")


def summary_of(db: Session, run: Run) -> str | None:
    """The `summary` the last Agent step or Model step of the Run gave, or None if none. A step that
    writes the Pull request's description is passed over.
    """
    query = (
        select(Step)
        .where(
            Step.run_id == run.id,
            col(Step.type).in_(ATTEMPT_STEP_TYPES),
            Step.state == "succeeded",
        )
        .order_by(col(Step.position).desc())
    )
    step = next((s for s in db.exec(query) if not describing.writes_description(s)), None)
    summary = (step.output or {}).get("summary") if step else None
    return summary if isinstance(summary, str) and summary else None


class _BadDelegation(Exception):
    """A Delegate step can't begin its Child Runs: `reason` is a code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class _ChildPlan:
    index: int  # in the list
    task_id: int
    title: str  # as cdeck wrote it
    body: str
    blockers: tuple[int, ...]  # the places in the list of those it builds on
    held: dict[str, Any] | None = None  # the text its Run holds, where the Run itself says


@dataclass(frozen=True)
class _Delegation:
    workflow: files.WorkflowFile
    gate: Step | None  # the Gate whose Answer approves each Child Run; None for Run children
    children: list[_ChildPlan]


@dataclass(frozen=True)
class Delegation:
    """What a Gate that a Delegate step names shows besides its message (ADR-0024): the Workflow
    the Child Runs will carry out, and the list as it will be written, or why it can't be.
    """

    workflow_id: str
    workflow_name: str
    items: list[tuple[str, str]]  # title and body of each Child Task, as they will be made
    problem: str | None
    stacked: int = 0  # how many items build on an earlier one


def notification_answers(run: Run, step: Step, definition: dict) -> list[str] | None:
    """The two answers a Gate's Notification offers as buttons (ADR-0051), or None for a Gate
    that is answered only in cdeck: one with other than two answers, one a Delegate step names
    in `approved_by` (an Approval needs its evidence), one with an answer that overrules findings
    (which it lists for you to see first), and the two Gates cdeck writes itself.
    """

    if is_cdecks_gate(step.key) or overruling.of_answers(definition):
        return None
    names = files.answer_names(definition)
    if len(names) != 2:
        return None
    for other in files.walk(run.workflow["steps"]):
        if other["type"] == "delegate" and other.get("approved_by") == step.key:
            return None
    return names


def delegate_steps_at(run: Run, gate_key: str) -> list[dict[str, Any]]:
    """The definitions of the Delegate steps of the Run that name the Gate in `approved_by`."""
    return [
        definition
        for definition in files.walk(run.workflow["steps"])
        if definition["type"] == DELEGATE.type and definition.get("approved_by") == gate_key
    ]


def delegations_at(db: Session, run: Run, steps: list[Step], gate_key: str) -> list[Delegation]:
    """What cdeck shows at the Gate of the Run with this id for each Delegate step that names it
    in `approved_by`: none for any other Gate.
    """

    found = []
    for definition in delegate_steps_at(run, gate_key):
        creating = definition_of(run, definition["tasks"])
        items: list[tuple[str, str]] = []
        stacked = 0
        problem = None
        if (moved := moved_issue_keys.explanation(creating)) is not None:
            problem = moved
        else:
            try:
                made = task_creating.plan(creating["create"], values_of(db, run, steps))
                items = [(item.title, item.body) for item in made]
                stacked = sum(1 for item in made if item.blocked_by)
            except task_creating.BadItems as error:
                problem = str(error)
        found.append(
            Delegation(
                workflow_id=definition["workflow"],
                workflow_name=files.peek_name(definition["workflow"]),
                items=items,
                problem=problem,
                stacked=stacked,
            )
        )
    return found


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def delegation_effect(delegation: Delegation, at_a_time: int) -> str:
    if delegation.problem is not None:
        return f"Creates nothing and begins no Child Run: {delegation.problem}"
    count = len(delegation.items)
    pace = "one at a time" if at_a_time == 1 else f"up to {at_a_time} at a time"
    effect = (
        f"Creates {_plural(count, 'Child Task', 'Child Tasks')} and begins a Child Run of "
        f"{delegation.workflow_name} on each, {pace}."
    )
    if delegation.stacked == 0:
        return f"{effect} None build on an earlier one."
    return f"{effect} {delegation.stacked} build on an earlier one, as a stack."


def delegating_answers(run: Run, gate_key: str, delegate_id: str) -> set[str] | None:
    """The answers of the Gate after which the Delegate step runs, where a Condition on the
    Gate's answer holds it in some cases only; None where no Condition so limits it. The Gate's
    own Guard is not looked at here (`guards.stopped_answers`).
    """
    for step in files.walk(run.workflow["steps"]):
        if step["type"] != "condition" or step["value"] != f"{gate_key}.answer":
            continue
        inside = {
            str(case)
            for case, branch in step["cases"].items()
            if any(s["id"] == delegate_id for s in files.walk(branch))
        }
        if inside:
            return inside
    return None


class DelegateKind(LookedAtKind):
    type = "delegate"
    group = "Child Tasks"

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        return carry_out_delegate_step(ctx, db, run, step)


class JoinKind(KindBase):
    """Waits for the Child Runs of a Delegate step: the Run is At a Join, and is looked at then,
    whatever state its Step is in.
    """

    type = "join"
    group = "Child Tasks"

    def begin(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        definition: dict[str, Any],
        steps: list[Step],
    ) -> Progress:
        return AtJoin()

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        return _carry_out_join(ctx, db, run, step)

    def resume(
        self,
        ctx: AgentSteps,
        db: Session,
        run: Run,
        task: Task,
        step: Step,
        steps: list[Step],
        limits: dict[str, Any],
    ) -> Progress:
        return AtJoin()  # waits for its Child Runs again, at its next look

    def can_accept(self, step: Step, last: Attempt | None) -> bool:
        return False


DELEGATE = DelegateKind()
JOIN = JoinKind()
