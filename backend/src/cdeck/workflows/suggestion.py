"""A suggestion of Triage's (ADR-0089): what a Step's `assess.suggest` says should become of a Task
that Triage just assessed, and the Gate cdeck adds for it, which is in no file. A Close suggestion
is that the Task should not be done; `blocked` is that it can't be begun before another.

This module reads the suggestion from the output, decides whether it counts, opens the Gate and
gives it as data. `suggestion_gate` carries out your Answer. Nothing here commits.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel
from sqlmodel import Session, col, select

from cdeck.board import note_marks, notes, routing, task_numbers
from cdeck.board.blockers import Blockers
from cdeck.board.models import ColumnName, Note, Project, Task, as_utc
from cdeck.board.projects import get_project
from cdeck.board.task_tree import TaskTree
from cdeck.workflows import carry_over_note, rendering
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import RunContext
from cdeck.workflows.run_lookup import (
    SUGGESTION_ACCEPT,
    SUGGESTION_GATE_KEY,
    SUGGESTION_REFUSE,
    latest_of_each_task,
)

DUPLICATE = "duplicate"
BLOCKED = "blocked"
# The values of the field `suggest.value` that suggest something. Any other suggests nothing.
SUGGESTIONS = {
    DUPLICATE: "is a duplicate of another Task",
    "already_done": "is already done",
    "not_worth_doing": "is not worth doing",
    BLOCKED: "is blocked by another Task",
}


# The highest number a Task could have: SQLite refuses a query that holds a greater one.
_MAX_NUMBER = 2**63 - 1


@dataclass(frozen=True)
class _Suggested:
    value: str  # one of SUGGESTIONS
    reason: str

    @property
    def blocks(self) -> bool:
        """Whether it suggests a blocker. Otherwise it is a Close suggestion."""
        return self.value == BLOCKED

    @property
    def duplicates(self) -> bool:
        return self.value == DUPLICATE


@dataclass(frozen=True)
class Suggestion(_Suggested):
    related: list[int]  # Task numbers of the Run's Project, as the output gave them


@dataclass(frozen=True)
class Assessed:
    """A first Assessment as Triage gave it, with what saving it takes."""

    kind: str
    effort: str
    areas: list[str]  # in Triage's order
    reason: str
    local: bool  # a Step had an Attempt on a local Backend, so no Approval passes on

    @property
    def assessment(self) -> routing.Assessment:
        return routing.Assessment(self.kind, self.effort, frozenset(self.areas))

    def given(self) -> dict[str, Any]:
        """The Assessment alone, as the Gate's record stores it."""
        return {"kind": self.kind, "effort": self.effort, "areas": self.areas}


@dataclass(frozen=True)
class Record(_Suggested):
    """What the Step of the suggestion's Gate holds, so that an Answer needs nothing from Triage's
    Step again.
    """

    related: list[dict[str, Any]]  # as `record_of` gives each Task
    assessed: Assessed

    @classmethod
    def of(cls, definition: dict[str, Any]) -> "Record":
        stored = definition["suggestion"]
        assessment = stored["assessment"]
        return cls(
            value=stored["value"],
            reason=stored["reason"],
            related=stored["related"],
            assessed=Assessed(
                assessment["kind"],
                assessment["effort"],
                list(assessment["areas"]),
                stored["assessment_reason"],
                stored["local"],
            ),
        )

    def stored(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "reason": self.reason,
            "related": self.related,
            "assessment": self.assessed.given(),
            "assessment_reason": self.assessed.reason,
            "local": self.assessed.local,
        }


def read(assess: dict[str, Any], output: dict[str, Any]) -> Suggestion | None:
    """What the output suggests by the step's `assess.suggest`, or None."""
    named = assess.get("suggest")
    if not named:
        return None
    value = rendering.as_text(output.get(named["value"]))
    if value not in SUGGESTIONS:
        return None
    reason = output.get(named["reason"])
    related = output.get(named["related"])
    return Suggestion(
        value=value,
        reason="" if reason is None else rendering.as_text(reason),
        related=[n for n in related if type(n) is int] if isinstance(related, list) else [],
    )


def hold(
    ctx: RunContext,
    db: Session,
    run: Run,
    step: Step,
    task: Task,
    project: Project,
    suggested: Suggestion,
    assessed: Assessed,
) -> bool:
    """Where the suggestion counts, hold the Run At a Gate and return True. Otherwise the Task goes
    on; a duplicate of nothing but Tasks in Intake gets each of those a Note first.
    """
    related = _named(db, task, suggested.related)
    if suggested.blocks:
        related = _may_block(db, task, related)
        if not related:
            return False
    if suggested.duplicates:
        tree = TaskTree.load(db, [task.project_id])
        related = not_below(tree, task, related)
        waiting = [t for t in related if _in_intake(tree, t)]
        related = [t for t in related if t not in waiting]
        if not related:
            for other in waiting:
                _note_the_one_in_intake(db, run, task, other, suggested.reason)
            return False
    record = Record(
        value=suggested.value,
        reason=suggested.reason,
        related=[record_of(t) for t in related],
        assessed=assessed,
    )
    _open_gate(ctx, db, run, project, record)
    return True


def record_of(task: Task) -> dict[str, Any]:
    return {"task_id": task.id, "number": task.number, "title": task.title}


def _named(db: Session, task: Task, numbers: list[int]) -> list[Task]:
    """The Tasks of the Task's Project with these numbers, in their order: not the Task itself, no
    number twice, and none that no Task has.
    """
    numbers = [n for n in numbers if 0 < n <= _MAX_NUMBER]
    query = select(Task).where(
        Task.project_id == task.project_id, Task.id != task.id, col(Task.number).in_(numbers)
    )
    found = {t.number: t for t in db.exec(query)}
    return [found[n] for n in dict.fromkeys(numbers) if n in found]


def not_below(tree: TaskTree, task: Task, others: list[Task]) -> list[Task]:
    """Those of the Tasks that are not below `task`: one below it is a part of it, so the Task is
    not a duplicate of that.
    """
    assert task.id is not None
    below = set(tree.descendants(task.id))
    return [t for t in others if t.id not in below]


def _may_block(db: Session, task: Task, named: list[Task]) -> list[Task]:
    """Those of the named Tasks that are open, that may block the Task and don't yet."""
    assert task.id is not None
    tree = TaskTree.load(db, [task.project_id])
    waits = Blockers.load(db, [task.project_id], tree)
    held = {b.id for b in waits.blockers_of(task.id)}
    return [
        t
        for t in named
        if t.id not in held
        and is_open(tree, t)
        and waits.blocker_refusal(t.id, task.id, None) is None
    ]


def _in_intake(tree: TaskTree, task: Task) -> bool:
    """Whether the Task waits in Intake, or below one there. One in Done does not wait."""
    assert task.id is not None
    return task.column != "done" and tree.intake_holder(task.id) is not None


def is_open(tree: TaskTree, task: Task) -> bool:
    return task.column != "done" and not _in_intake(tree, task)


def _note_the_one_in_intake(db: Session, run: Run, task: Task, other: Task, reason: str) -> None:
    """Say on the Task in Intake that it looks like a duplicate of `task`: once per Run."""
    query = select(Note.id).where(
        Note.task_id == other.id,
        Note.run_id == run.id,
        Note.author == note_marks.CDECK,
        col(Note.category).is_(None),
        # A deleted Run's id can be reused: only a Note written since this Run began.
        Note.created_at >= run.created_at,
    )
    if db.exec(query).first() is not None:
        return
    text = f"This Task looks like a duplicate of {task_numbers.name(task.number)}: {task.title}"
    if reason.strip():
        text += f"\n\nTriage's reason: {reason.strip()}"
    write_note(db, run, other, text, None)


def write_note(db: Session, run: Run, task: Task, text: str, step_key: str | None) -> None:
    """A plain Note by cdeck on a Task, with the Run. A text too long for a Note is cut off."""
    assert task.id is not None
    db.add(
        Note(
            task_id=task.id,
            author=note_marks.CDECK,
            text=text[: notes.NOTE_MAX_LENGTH],
            run_id=run.id,
            step_key=step_key,
        )
    )


def _open_gate(ctx: RunContext, db: Session, run: Run, project: Project, record: Record) -> None:
    assert run.id is not None
    if record.blocks:
        them = "it" if len(record.related) == 1 else "them"
        choices = (
            f"Accept to add {_blockers_named(record)}, or refuse to go on without {them}. "
            "The Task goes to its Track either way."
        )
    else:
        choices = "Accept to finish it as wontfix, or refuse to go on with it."
    lines = [
        f"Triage suggests that this Task {SUGGESTIONS[record.value]}. {choices}",
        f"Reason given: {record.reason}",
    ]
    if record.related:
        named = ", ".join(f"{task_numbers.name(t['number'])} {t['title']}" for t in record.related)
        lines.append(f"Related Tasks: {named}")
    lines.append(f"Assessment given: {carry_over_note.describe(record.assessed.given())}")
    lines.append(f"The Track it would have: {_track_of(record.assessed, project)}.")
    step = Step(
        run_id=run.id,
        key=SUGGESTION_GATE_KEY,
        position=len(list(db.exec(select(Step.id).where(Step.run_id == run.id)))),
        type="gate",
        definition={
            "id": SUGGESTION_GATE_KEY,
            "type": "gate",
            "message": "\n".join(lines),
            "answers": [SUGGESTION_ACCEPT, SUGGESTION_REFUSE],
            "suggestion": record.stored(),
        },
    )
    db.add(step)
    ctx.wait_at_gate(db, run, step)


def question(value: str, numbers: list[int]) -> str:
    """What the suggestion asks you, in the few words of the Card, the Desk and the Notification.
    `numbers` are those of the related Tasks, of which the first is named.
    """
    first = task_numbers.name(numbers[0]) if numbers else None
    if first and len(numbers) > 1:
        first += f" and {len(numbers) - 1} more"
    if value == DUPLICATE:
        return f"Duplicate of {first}?" if first else "Duplicate?"
    if value == BLOCKED:
        return f"Blocked by {first}?" if first else "Blocked?"
    return "Already done?" if value == "already_done" else "Not worth doing?"


def question_of(definition: dict[str, Any]) -> str:
    """The question of the Gate that `definition` describes."""
    record = Record.of(definition)
    return question(record.value, [t["number"] for t in record.related])


def answer_effects(definition: dict[str, Any]) -> dict[str, str]:
    """What each Answer of the Gate that `definition` describes will do."""
    record = Record.of(definition)
    if not record.blocks:
        return {
            SUGGESTION_ACCEPT: "Ends the Run, and finishes the Task as wontfix.",
            SUGGESTION_REFUSE: "Saves the Assessment, and the Task goes on to its Track.",
        }
    rest = "saves the Assessment, and the Task goes on to its Track."
    return {
        SUGGESTION_ACCEPT: f"Adds {_blockers_named(record)}, {rest}",
        SUGGESTION_REFUSE: f"Adds no blocker, {rest}",
    }


def _blockers_named(record: Record) -> str:
    return "the blocker" if len(record.related) == 1 else "the blockers"


def _track_of(assessed: Assessed, project: Project) -> str:
    return routing.route(assessed.assessment, project.track_rules).track.name


# --- As data -------------------------------------------------------------------------------


class RelatedTaskRead(BaseModel):
    task_id: int
    number: int
    title: str
    column: ColumnName
    parent_id: int | None  # a Child Task in Later is Open, whichever Column it is stored in


class SuggestedAssessmentRead(BaseModel):
    kind: str
    effort: str
    areas: list[str]


class SuggestionRead(BaseModel):
    """What Triage suggested at the Gate cdeck added for it. The reason is text from an Agent."""

    run_id: int
    value: str  # duplicate, already_done, not_worth_doing or blocked
    question: str  # what the Card, the Desk and the Notification say of it
    reason: str
    related: list[RelatedTaskRead]  # those that still exist
    assessment: SuggestedAssessmentRead  # what Triage gave, saved only if you refuse
    track: str  # the Track the Project's rules give that Assessment now
    answer: Literal["accept", "refuse"] | None  # None while the Gate waits


def of_run(db: Session, run: Run) -> SuggestionRead | None:
    """The suggestion of the Run, while it waits for your Answer and once it has one."""
    query = select(Step).where(Step.run_id == run.id, Step.key == SUGGESTION_GATE_KEY)
    step = db.exec(query).first()
    if step is None or step.state not in ("waiting", "succeeded"):
        return None
    task = db.get(Task, run.task_id)
    assert task is not None and run.id is not None
    return _reads(db, [(run.id, task, step)])[task.id]


def of_tasks(db: Session, tasks: Sequence[Task]) -> dict[int, SuggestionRead]:
    """By Task id, what each Task's Card says: the suggestion that waits at its latest Run's Gate,
    or, for a Task in Done, the Close suggestion you accepted and so finished it.
    """
    latest = latest_of_each_task([t.id for t in tasks if t.id is not None])
    query = (
        select(Run, Step)
        .join(latest, latest.c.id == col(Run.id))
        .join(Step, col(Step.run_id) == col(Run.id))
        .where(Step.key == SUGGESTION_GATE_KEY)
    )
    by_id = {t.id: t for t in tasks}
    found = []
    for run, step in db.exec(query):
        task = by_id[run.task_id]
        if _on_the_card(task, run, step):
            assert run.id is not None
            found.append((run.id, task, step))
    return _reads(db, found)


def _on_the_card(task: Task, run: Run, step: Step) -> bool:
    if run.state == "at_gate":
        return step.state == "waiting"
    if task.column != "done" or (step.output or {}).get("answer") != SUGGESTION_ACCEPT:
        return False
    if Record.of(step.definition or {}).blocks:
        return False  # accepting it added a blocker, and did not finish the Task
    # Taken out of Done since, it is not what finished it this time.
    left = task.left_done_at
    return left is None or step.finished_at is None or as_utc(left) < as_utc(step.finished_at)


def _reads(db: Session, found: list[tuple[int, Task, Step]]) -> dict[int, SuggestionRead]:
    records = {task.id: Record.of(step.definition) for _, task, step in found if step.definition}
    ids = {t["task_id"] for record in records.values() for t in record.related}
    tasks = {t.id: t for t in db.exec(select(Task).where(col(Task.id).in_(ids)))} if ids else {}
    reads = {}
    for run_id, task, step in found:
        assert task.id is not None
        record = records[task.id]
        related = [tasks[t["task_id"]] for t in record.related if t["task_id"] in tasks]
        reads[task.id] = SuggestionRead(
            run_id=run_id,
            value=record.value,
            question=question(record.value, [t.number for t in related]),
            reason=record.reason,
            related=[
                RelatedTaskRead(
                    task_id=t.id,
                    number=t.number,
                    title=t.title,
                    column=t.column,
                    parent_id=t.parent_id,
                )
                for t in related
            ],
            assessment=SuggestedAssessmentRead(**record.assessed.given()),
            track=_track_of(record.assessed, get_project(db, task.project_id)),
            answer=(step.output or {}).get("answer"),
        )
    return reads
