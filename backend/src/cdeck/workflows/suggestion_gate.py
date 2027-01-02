"""Your Answer at the Gate of a suggestion of Triage's (ADR-0089).

Accepting a Close suggestion: the Run ends as Completed, and then the Task is finished as `wontfix`
by the very finish your own press makes, which asks its questions before anything changes. Refusing
any suggestion: the Assessment Triage gave is saved and the Run ends as Triage's Run does without a
suggestion. Accepting `blocked` does the same, after adding the blockers as yours.
"""

from collections.abc import Callable, Collection

from sqlmodel import Session, col, select

from cdeck.board import blockers, finishing, task_numbers
from cdeck.board.authors import Author
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.board.parent_rules import ChildrenAnswer
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.board.task_tree import TaskTree
from cdeck.workflows import suggestion, track_changes
from cdeck.workflows.models import Run, Step, utcnow
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import SUGGESTION_ACCEPT


def answered(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    output: dict,
    changed: Callable[[], object],
    children: ChildrenAnswer | None,
    runs_answered: Collection[int] | None,
) -> None:
    """Carry out the Answer in `output`. Raises, with nothing saved, for what stops it: the Gate
    then stays waiting. Accepting a Close suggestion commits; `children` and `runs_answered` are the
    answers to the questions of its finish.
    """
    record = (step.definition or {})["suggestion"]
    accepted = output["answer"] == SUGGESTION_ACCEPT
    if accepted and record["value"] != suggestion.BLOCKED:
        _close(ctx, db, run, step, output, record, changed, children, runs_answered)
    else:
        _go_on(ctx, db, run, step, output, record, add_blockers=accepted)


def _settle(step: Step, output: dict) -> None:
    step.output = output
    step.state, step.finished_at = "succeeded", utcnow()


def _still_there(db: Session, task: Task, record: dict) -> list[Task]:
    """The related Tasks of the record that still exist, in its order."""
    ids = [t["task_id"] for t in record["related"]]
    query = select(Task).where(col(Task.id).in_(ids), Task.project_id == task.project_id)
    stored = {t.id: t for t in db.exec(query)}
    # A Task's id is never given out again, so one that is not found is gone.
    return [stored[i] for i in ids if i in stored]


def _keep_related(step: Step, record: dict, related: list[Task]) -> None:
    """Record on the Step which related Tasks your Answer was carried out on."""
    left = {**record, "related": [suggestion.record_of(t) for t in related]}
    step.definition = {**(step.definition or {}), "suggestion": left}


def _close(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    output: dict,
    record: dict,
    changed: Callable[[], object],
    children: ChildrenAnswer | None,
    runs_answered: Collection[int] | None,
) -> None:
    task = get_task(db, run.task_id)
    related = _still_there(db, task, record)
    tree = TaskTree.load(db, [task.project_id])
    if record["value"] == suggestion.DUPLICATE:
        # One moved below this Task meanwhile counts as gone.
        related = suggestion.not_below(tree, task, related)
    if record["value"] == suggestion.DUPLICATE and not related:
        raise RuleViolation(
            "suggestion_related_gone",
            "The Tasks this one was said to duplicate are gone or now below it, so it was not "
            "finished. Refuse the suggestion, or Cancel the Run.",
        )
    _settle(step, output)
    _keep_related(step, record, related)
    track_changes.end_run_at_step(ctx, db, run, by_answer=True)
    if record["value"] == suggestion.DUPLICATE:
        said = f"{task_numbers.name(task.number)} was closed as a duplicate of this Task."
        text = "\n\n".join(p for p in (said, task.title, task.body) if p)
        for other in related:
            if suggestion.is_open(tree, other):
                suggestion.write_note(db, run, other, text, step.key)
    assert task.id is not None and ctx.session_host is not None
    finishing.finish_task(
        db,
        ctx.session_host,
        ctx.git,
        changed,
        task.id,
        wontfix=True,
        children=children,
        author=Author.USER,
        caller_session=None,
        runs_answered=runs_answered,
    )


def _go_on(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    output: dict,
    record: dict,
    *,
    add_blockers: bool,
) -> None:
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    stored = record["assessment"]
    gone = track_changes.removed_values(project, stored["kind"], stored["areas"])
    if gone:
        raise RuleViolation(
            "assessment_value_removed",
            f"{' and '.join(gone)} was removed while this Gate waited, so the Assessment can't be "
            "saved. Add it again, then answer.",
        )
    if add_blockers:
        # Added before the Follow-on Run begins, which so waits for them.
        _keep_related(step, record, _add_blockers(db, task, record))
    _settle(step, output)
    track_changes.first_assessment(
        ctx,
        db,
        run,
        task,
        project,
        suggestion.assessment_of(stored),
        list(stored["areas"]),
        record["assessment_reason"],
        local=record["local"],
        by_answer=True,
    )


def _add_blockers(db: Session, task: Task, record: dict) -> list[Task]:
    """Block the Task by those of the record that are still there and not in Done, as the user's.
    One that may not block it any more is refused, which names it.
    """
    assert task.id is not None
    still_open = [t for t in _still_there(db, task, record) if t.column != "done"]
    for blocker in still_open:
        assert blocker.id is not None
        blockers.add_users_blocker(db, task.id, blocker.id)
    return still_open
