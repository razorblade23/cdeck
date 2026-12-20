"""Assessment changes (ADR-0061, amending ADR-0026): what a Step's `assess` gives, setting the
Task's first Assessment, and beginning the Run of the Workflow the Project's Tracks route it to.

A Triage step's Assessment is saved, routing works out the Track, and the Run ends there as
Completed with a follow-on Run begun on its Approval. Revising the Assessment of a Task that is
already triaged (an Escalate) is not built yet: the Step fails with that reason.

Free functions that take the `RunContext`, as in `run_children`.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, select

from cdeck.board import kinds, labels, routing, track_workflow
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.workflows import carry_over_note, files, follow_on_notes, rendering
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import AgentSteps, RunContext
from cdeck.workflows.run_lookup import last_attempt, matching_field

ESCALATE_NOT_BUILT = (
    "Escalate is not built yet: this Task is already triaged, so a Step can't revise its "
    "Assessment."
)


@dataclass(frozen=True)
class AssessmentChange:
    """What a Step's output gives of the Task's Assessment: the parts it names (None for a part
    it leaves as it is), and why.
    """

    kind: str | None
    effort: str | None
    areas: list[str] | None
    reason: str


def assessment_change(assess: dict[str, Any] | None, output: Any) -> AssessmentChange | None:
    """What the output gives by the step's `assess`, or None if it gives nothing."""
    if not assess or matching_field(assess["when"], output) is None:
        return None
    reason = rendering.as_text(output[assess["reason"]])
    # `overlaps` is an advisory hint: it only adds to the reason, never changes the Assessment.
    numbers = output.get(assess["overlaps"]) if "overlaps" in assess else None
    if isinstance(numbers, list):
        seen = list(dict.fromkeys(n for n in numbers if isinstance(n, int)))
        if seen:
            reason = f"{reason.rstrip()} Overlaps open {', '.join(f'#{n}' for n in seen)}."

    def text(key: str) -> str | None:
        field = assess.get(key)
        value = output.get(field) if field else None
        return None if value in (None, "") else rendering.as_text(value)

    areas = output.get(assess["areas"]) if "areas" in assess else None
    return AssessmentChange(
        kind=text("kind"),
        effort=text("effort"),
        areas=[rendering.as_text(a) for a in areas] if isinstance(areas, list) else None,
        reason=reason,
    )


def offering(
    schema: dict[str, Any] | None,
    assess: dict[str, Any] | None,
    kind_names: list[str],
    area_names: list[str],
) -> dict[str, Any] | None:
    """The step's `output` schema as an Attempt is given it: the `enum` of the field `assess.kind`
    names holds every Kind and that of the items of `assess.areas` every Area of the Project, where
    the file gives none (ADR-0061). A hand-written `enum` keeps its order, less any value removed
    since. A Project with no Areas gives none: the list must be empty.
    """
    if not schema or not assess:
        return schema
    properties = dict(schema.get("properties", {}))
    name = assess.get("kind")
    if name in properties:
        field = dict(properties[name])
        field["enum"] = _offered(field.get("enum"), kind_names)
        properties[name] = field
    name = assess.get("areas")
    if name in properties:
        field = dict(properties[name])
        items = dict(field.get("items", {}))
        if area_names:
            items["enum"] = _offered(items.get("enum"), area_names)
        else:
            items.pop("enum", None)
            field["maxItems"] = 0
        field["items"] = items
        properties[name] = field
    return {**schema, "properties": properties}


def _offered(written: Any, names: list[str]) -> list[str]:
    if isinstance(written, list):
        kept = [v for v in written if rendering.as_text(v) in names]
        return kept or list(names)
    return list(names)


def change_assessment(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    change: AssessmentChange,
    *,
    local: bool = False,
) -> None:
    """Apply the Assessment the output of the Step the Run is at gave. For an untriaged Task it is
    the first one: it is saved, routing works out the Track, the Run ends Completed at once with
    every later Step Skipped, and the Workflow of the Track begins as a new Run on the ending
    Run's Approval. Where a Step had an Attempt on a local Backend (`local`), the Assessment is
    saved but the Approval does not pass on and no Run begins (ADR-0028). A Task already triaged
    can't be revised yet.
    """
    task = get_task(db, run.task_id)
    if task.assessment is not None:
        ctx.fail(run, step, "escalate_not_built", ESCALATE_NOT_BUILT)
        return
    if change.kind is None or change.effort is None:
        message = "Triage must give the Task a Kind and an Effort, and this Step gave neither."
        if change.kind is None and change.effort is not None:
            message = "Triage must give the Task a Kind, and this Step gave none."
        elif change.effort is None and change.kind is not None:
            message = "Triage must give the Task an Effort, and this Step gave none."
        ctx.fail(run, step, "assessment_incomplete", message)
        return
    project = get_project(db, task.project_id)
    known_areas = [area["name"] for area in project.areas]
    areas = list(dict.fromkeys(change.areas or []))
    removed = [f"the Area {a}" for a in areas if a not in known_areas]
    if change.kind not in kinds.kind_names(db):
        removed.insert(0, f"the Kind {change.kind}")
    if removed:
        # Removed from Settings or the Project while the step worked: the step can be retried.
        assert step.id is not None
        if (last := last_attempt(db, step.id)) is not None:
            last.state, last.reason = "failed", "assessment_value_removed"
        message = f"{' and '.join(removed)} was removed while this Run worked. Retry the step."
        ctx.fail(run, step, "assessment_value_removed", message)
        return
    assessment = routing.Assessment(change.kind, change.effort, frozenset(areas))
    found = routing.route(assessment, project.track_rules)
    task.kind, task.effort, task.areas = change.kind, change.effort, areas
    task.assessment_source, task.assessment_run_id = "triage", run.id
    task.assessment_reason, task.updated_at = change.reason, utcnow()
    task.track_awaits_dispatch = False
    db.add(task)
    run.track_to, run.track_to_reason = found.track.name, change.reason
    _end_run_at_step(ctx, db, run)
    _begin_follow_on(ctx, db, run, task, project, found, local=local)


def _end_run_at_step(ctx: RunContext, db: Session, run: Run) -> None:
    """Complete the Run where it is, with every Step it has not reached Skipped."""
    assert run.id is not None
    rows = list(db.exec(select(Step).where(Step.run_id == run.id)))
    recorded = {step.key for step in rows}
    position = max((step.position for step in rows), default=-1) + 1
    for skipped in files.walk(run.workflow["steps"]):
        if skipped["id"] not in recorded:
            db.add(
                Step(
                    run_id=run.id,
                    key=skipped["id"],
                    position=position,
                    type=skipped["type"],
                    definition=skipped,
                    state="skipped",
                    finished_at=utcnow(),
                )
            )
            position += 1
    run.state, run.finished_at = "completed", utcnow()


def settle_track_gate(ctx: AgentSteps, db: Session, run: Run, step: Step) -> None:
    """Carry on a Run After the Answer to a Track Gate that an earlier cdeck added: the Run is
    Completed. Nothing adds such a Gate yet (Escalate will); an old one has no Assessment to move
    the Task to, so its Answer changes nothing.
    """
    _end_run_at_step(ctx, db, run)
    run.track_note = "This Gate was added before Assessments, so its Answer changed nothing."


def _begin_follow_on(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    task: Task,
    project: Project,
    found: routing.Routed,
    local: bool = False,
) -> None:
    """The Task's new Assessment is saved: write the Carry-over Note, then begin the Workflow of
    its Track as a new Run, approved by the ending Run's Approval. A Track whose Workflow is
    `human` begins nothing: the Task gets the `ready-for-human` Label and you are told. Where
    `local` (a local Backend had an Attempt of the Step), no Run begins: the Task waits for your
    Dispatch (ADR-0028).
    """
    track = found.track.name
    reason = run.track_to_reason or ""
    # Written even where no Follow-on Run begins (a local Track): it is your record, and your
    # Dispatch later reads the Task and holds it (ADR-0059).
    carry_over_note.write(db, run, None, track, reason)
    if found.track.workflow == routing.HUMAN:
        labels.put_label(db, task.id, labels.READY_FOR_HUMAN, "cdeck", run.id)
        ctx.notify("notify", run, f"The Task moved to the {track} Track. It needs you.")
        return
    if local:
        task.track_awaits_dispatch = True
        run.track_note = (
            f"The {track} Track came from a local Backend, so its Approval did not pass on. "
            "It is waiting for you to Dispatch the Track's Workflow (▷ Run)."
        )
        return
    db.flush()  # the ending Run is Completed before the next begins
    pick = track_workflow.resolve(task, project, ctx.validation_context(db))
    if pick.workflow_id is None:
        return  # the Card shows why
    workflow = ctx.read_workflow(db, task, pick.workflow_id)
    assert workflow.document is not None
    follow = Run(
        task_id=task.id,
        workflow_id=workflow.id,
        workflow_name=workflow.name,
        workflow=workflow.document,
        task_title=run.task_title,
        issue_number=run.issue_number,
        issue_url=run.issue_url,
        issue_title=run.issue_title,
        issue_body=run.issue_body,
        issue_comments=run.issue_comments,
        task_body=run.task_body,
        task_notes=follow_on_notes.held_by_follow_on(db, run),
        **track_workflow.run_fields(task, project),
        carried_from_run_id=run.id,
        # The model chosen at Dispatch carries on with its Agent, as it does to a Child Run,
        # even if the Agent no longer offers it.
        model=run.model,
        model_agent=run.model_agent,
    )
    db.add(follow)
    db.flush()
    run.follow_on_run_id = follow.id
    ctx.begin_next(db, follow, task)
    if follow.state == "queued":  # git is asked once this is committed
        ctx.check_merges_after_commit(task.id)
