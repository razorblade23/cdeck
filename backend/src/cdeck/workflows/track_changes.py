"""Assessment changes (ADR-0061, amending ADR-0026): what a Step's `assess` gives, setting the
Task's first Assessment, revising it (an Escalate), and beginning the Run of the Workflow the
Project's Tracks route it to.

A Triage step's Assessment is saved, routing works out the Track, and the Run ends there as
Completed with a follow-on Run begun on its Approval. An Escalate gives only the parts it revises:
if routing gives the same Track the Assessment is saved, the change is recorded on the Run and the
Run carries on; if it gives another, the Run ends, and the move waits At a Gate cdeck adds unless
the new Track's Workflow is `human`.

Free functions that take the `RunContext`, as in `run_children`.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, select

from cdeck.board import kinds, labels, routing, track_workflow
from cdeck.board.models import AssessmentSource, Project, Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.workflows import (
    assessment_note,
    carry_over_note,
    files,
    follow_on_notes,
    merge_verdict,
    rendering,
    suggestion,
)
from cdeck.workflows.models import Run, Step, live
from cdeck.workflows.run_context import AgentSteps, RunContext
from cdeck.workflows.run_lookup import (
    TRACK_GATE_KEY,
    TRACK_GO,
    TRACK_NO,
    last_attempt,
    matching_field,
)
from cdeck.workflows.suggestion import Suggestion


@dataclass(frozen=True)
class AssessmentChange:
    """What a Step's output gives of the Task's Assessment: the parts it names (None for a part
    it leaves as it is), and why.
    """

    kind: str | None
    effort: str | None
    areas: list[str] | None
    reason: str
    note: str | None = None  # the text of the field `assess.note` names
    suggestion: Suggestion | None = None  # what `assess.suggest` says (ADR-0089)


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
        note=text("note"),
        suggestion=suggestion.read(assess, output),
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
) -> bool:
    """Apply the Assessment the output of the Step the Run is at gave; True where the Run goes on
    to its next Step (an Escalate that leaves the Track as it was).

    For an untriaged Task it is the first Assessment. A Close suggestion that counts holds the
    Run At a Gate first, with nothing saved (ADR-0089). Otherwise it is saved, routing works out
    the Track, the Run ends Completed at once with every later Step Skipped, and the Workflow of
    the Track begins as a new Run on the ending Run's Approval. Where a Step had an Attempt on a
    local Backend (`local`), the Assessment is saved but the Approval does not pass on and no Run
    begins (ADR-0028).

    For a Task already triaged (an Escalate) the parts the Step gave replace those of its
    Assessment (the `areas` replace the list) and routing works out the Track again. The same
    Track: the Assessment is saved and the change recorded on the Run. Another: the Run ends,
    and a move to a Track whose Workflow is `human` is made at once, any other waits At a Gate.
    """
    task = get_task(db, run.task_id)
    before = task.assessment
    if before is None and (change.kind is None or change.effort is None):
        message = "Triage must give the Task a Kind and an Effort, and this Step gave neither."
        if change.kind is None and change.effort is not None:
            message = "Triage must give the Task a Kind, and this Step gave none."
        elif change.effort is None and change.kind is not None:
            message = "Triage must give the Task an Effort, and this Step gave none."
        ctx.fail(run, step, "assessment_incomplete", message)
        return False
    project = get_project(db, task.project_id)
    kind = change.kind or (before.kind if before else "")
    effort = change.effort or (before.effort if before else "")
    areas = list(dict.fromkeys(change.areas if change.areas is not None else task.areas))
    if removed := removed_values(project, kind, areas):
        # Removed from the Project while the step worked: the step can be retried.
        assert step.id is not None
        if (last := last_attempt(db, step.id)) is not None:
            last.state, last.reason = "failed", "assessment_value_removed"
        message = f"{' and '.join(removed)} was removed while this Run worked. Retry the step."
        ctx.fail(run, step, "assessment_value_removed", message)
        return False
    # The Assessment is accepted. The Note is written before it is saved or a Gate waits for it.
    assert task.id is not None
    assessment_note.write(db, run.id, task.id, step.key, change.note)
    after = routing.Assessment(kind, effort, frozenset(areas))
    if before is None:
        if change.suggestion is None or not suggestion.hold(
            ctx,
            db,
            run,
            step,
            task,
            project,
            change.suggestion,
            after,
            areas,
            change.reason,
            local,
        ):
            first_assessment(ctx, db, run, task, project, after, areas, change.reason, local=local)
        return False
    found = routing.route(after, project.track_rules)
    # The Track the Run is on is the one it recorded as it began, not what today's rules give
    # the old Assessment.
    if run.track is not None:
        was = routing.Routed(routing.TrackRule(name=run.track, workflow=""), run.track_place or 0)
    else:
        was = routing.route(before, project.track_rules)
    if found.track.name == was.track.name:
        _save_assessment(task, after, areas, "escalation", run, change.reason)
        record = {
            "before": track_workflow.assessment_json(before),
            "after": track_workflow.assessment_json(after),
            "reason": change.reason,
            "source": "escalation",
            "track": found.track.name,
            "place": found.place,
        }
        run.assessment_changes = [*(run.assessment_changes or []), record]
        return True
    run.track_to, run.track_to_reason = found.track.name, change.reason
    moved = _Move(was, before, after)
    if found.track.workflow == routing.HUMAN:
        _save_assessment(task, after, areas, "escalation", run, change.reason)
        end_run_at_step(ctx, db, run)
        _begin_follow_on(ctx, db, run, task, project, found, moved=moved)
    else:
        _wait_for_go(ctx, db, run, task, project, found, moved)
    return False


def removed_values(project: Project, kind: str, areas: list[str]) -> list[str]:
    """What of an Assessment the Project no longer has, as a message names each."""
    known = {area["name"] for area in project.areas}
    removed = [f"the Area {a}" for a in areas if a not in known]
    if kind not in kinds.names(project):
        removed.insert(0, f"the Kind {kind}")
    return removed


def first_assessment(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    task: Task,
    project: Project,
    after: routing.Assessment,
    areas: list[str],
    reason: str,
    *,
    local: bool,
    by_answer: bool = False,
) -> None:
    """Save the Task's first Assessment, end the Run and begin the Workflow of its Track, as
    Triage's Run does, whether it did so at once or after you refused its Close suggestion.
    """
    found = routing.route(after, project.track_rules)
    _save_assessment(task, after, areas, "triage", run, reason)
    run.track_to, run.track_to_reason = found.track.name, reason
    end_run_at_step(ctx, db, run, by_answer=by_answer)
    # A carried Approval is not passed on twice. (Normally unreachable: a Run begun by a carried
    # Approval is on a triaged Task, and an Assessment is not cleared while a Run is unfinished.)
    carried = run.carried_from_run_id is not None and run.approved_by_gate is None
    _begin_follow_on(ctx, db, run, task, project, found, local=local, carried=carried)


@dataclass(frozen=True)
class _Move:
    """What an Escalate moves a Task from: the Track it was on and the Assessment it had, and the
    one it would have now.
    """

    was: routing.Routed
    before: routing.Assessment
    after: routing.Assessment


def _save_assessment(
    task: Task,
    assessment: routing.Assessment,
    areas: list[str],
    source: AssessmentSource,
    run: Run,
    reason: str,
) -> None:
    task.kind, task.effort, task.areas = assessment.kind, assessment.effort, areas
    task.assessment_source, task.assessment_run_id = source, run.id
    task.assessment_reason, task.updated_at = reason, utcnow()
    task.track_awaits_dispatch = False


def end_run_at_step(ctx: RunContext, db: Session, run: Run, *, by_answer: bool = False) -> None:
    """Complete the Run where it is, with every Step it has not reached Skipped."""
    assert run.id is not None
    rows = list(db.exec(select(Step).where(Step.run_id == run.id)))
    recorded = {step.key for step in live(rows)}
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
    merge_verdict.ended_before(db, ctx.git, run, by_answer=by_answer)


def _wait_for_go(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    task: Task,
    project: Project,
    found: routing.Routed,
    move: _Move,
) -> None:
    """Hold the Run At the Gate cdeck records itself, which is in no file: it shows the Assessment
    before and after, the old Track and the new one, the reason and the Workflow that would run,
    and answers `go` or `no`. The old Assessment is kept until it is answered. The Run's copy of
    the file is not edited.
    """
    assert run.id is not None
    reason = run.track_to_reason or ""
    picked = track_workflow.resolve(task, project, ctx.validation_context(db), rule=found.track)
    workflow = picked.workflow_name or f"none ({picked.refusal_reason})"
    before, after = (track_workflow.assessment_json(a) for a in (move.before, move.after))
    message = (
        f"Move the Task from the {move.was.track.name} Track to {found.track.name}?\n"
        f"Assessment before: {carry_over_note.describe(before)}\n"
        f"Assessment after: {carry_over_note.describe(after)}\n"
        f"Rule that matched: {found.track.name} (rule {found.place + 1}).\n"
        f"Reason given: {reason}\n"
        f"The Workflow that would run: {workflow}."
    )
    step = Step(
        run_id=run.id,
        key=TRACK_GATE_KEY,
        position=len(list(db.exec(select(Step).where(Step.run_id == run.id)))),
        type="gate",
        definition={
            "id": TRACK_GATE_KEY,
            "type": "gate",
            "message": message,
            "answers": [TRACK_GO, TRACK_NO],
            "track_change": {
                "from_track": move.was.track.name,
                "to_track": found.track.name,
                "reason": reason,
                "workflow_name": picked.workflow_name,
                "workflow_id": picked.workflow_id,
                "assessment_before": before,
                "assessment_after": after,
                "from_place": move.was.place,
                "to_place": found.place,
            },
        },
    )
    db.add(step)
    ctx.wait_at_gate(db, run, step)


_UNRECORDED: Any = object()  # a Gate made before it recorded the Workflow file id it showed


def settle_track_gate(ctx: AgentSteps, db: Session, run: Run, step: Step) -> None:
    """Carry the Run on after the Answer to its Track Gate: `go` saves the new Assessment and
    begins the Workflow of its Track as a new Run, approved by the Answer; `no` keeps the old
    Assessment. The Run is Completed either way. A Gate that an earlier cdeck added has no
    Assessment to move the Task to, so its Answer changes nothing.

    The Answer is the Approval of what the Gate showed. Where the Project's rules were edited
    while it waited and now give another Track or Workflow, no Run begins: the Task awaits your
    Dispatch.
    """
    change = (step.definition or {}).get("track_change") or {}
    end_run_at_step(ctx, db, run, by_answer=True)
    if "assessment_after" not in change:
        run.track_note = "This Gate was added before Assessments, so its Answer changed nothing."
        return
    task = get_task(db, run.task_id)
    if (step.output or {}).get("answer") != TRACK_GO:
        run.track_note = (
            f"You answered no, so the Assessment stays as it was and the Task stays on the "
            f"{change['from_track']} Track."
        )
        run.track_to = run.track_to_reason = None  # it never moved
        return
    project = get_project(db, task.project_id)
    stored = change["assessment_after"]
    areas = list(stored["areas"])
    after = routing.Assessment(stored["kind"], stored["effort"], frozenset(areas))
    old = change["assessment_before"]
    before = routing.Assessment(old["kind"], old["effort"], frozenset(old["areas"]))
    reason = run.track_to_reason or change["reason"]
    _save_assessment(task, after, areas, "escalation", run, reason)
    found = routing.route(after, project.track_rules)
    was = routing.Routed(
        routing.TrackRule(name=change["from_track"], workflow=""), change["from_place"] or 0
    )
    run.track_to = found.track.name
    shown_workflow = change.get("workflow_id", _UNRECORDED)
    changed = found.track.name != change["to_track"]
    if shown_workflow is not _UNRECORDED and not changed:
        shown = track_workflow.resolve(task, project, ctx.validation_context(db), rule=found.track)
        changed = shown.workflow_id != shown_workflow
    _begin_follow_on(
        ctx,
        db,
        run,
        task,
        project,
        found,
        gate=step,
        moved=_Move(was, before, after),
        rules_changed=changed,
    )


def _begin_follow_on(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    task: Task,
    project: Project,
    found: routing.Routed,
    local: bool = False,
    gate: Step | None = None,
    moved: _Move | None = None,
    rules_changed: bool = False,
    carried: bool = False,
) -> None:
    """The Task's new Assessment is saved: write the Carry-over Note, then begin the Workflow of
    its Track as a new Run, approved by the ending Run's Approval, or by the Answer at `gate`
    where an Escalate's move was answered `go`. A Track whose Workflow is
    `human` begins nothing: the Task gets the `ready-for-human` Label and you are told. Where
    `local` (a local Backend had an Attempt of the Step), no Run begins: the Task waits for your
    Dispatch (ADR-0028). So it does where the ending Run was approved by a Take on, this is the
    first Assessment (no `moved`) and the Track does not start when taken on (ADR-0082). So it
    does where `rules_changed`: the Answer at `gate` approved a Track
    or Workflow other than the one now given. So it does where `carried`: the ending Run's own
    Approval was carried over, and a carried Approval is not passed on a second time.
    """
    track = found.track.name
    reason = run.track_to_reason or ""
    # Written even where no Follow-on Run begins (a local Track): it is your record, and your
    # Dispatch later reads the Task and holds it (ADR-0059).
    if moved is None:
        carry_over_note.write(db, run, None, track, reason)
    else:
        carry_over_note.write(
            db,
            run,
            moved.was.track.name,
            track,
            reason,
            (
                track_workflow.assessment_json(moved.before),
                track_workflow.assessment_json(moved.after),
            ),
        )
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
    if carried:
        task.track_awaits_dispatch = True
        run.track_note = (
            f"This Run began by an Approval carried over from the Run before it, which is not "
            f"passed on again. The Task is on the {track} Track: Dispatch it to run."
        )
        return
    if moved is None and run.approved_by_take_on and not found.track.start_when_taken_on:
        task.track_awaits_dispatch = True
        run.track_note = (
            f"Start when taken on is off for the {track} Track, so taking the Task on did not "
            "approve its Workflow. It is waiting for you to Dispatch it (▷ Run)."
        )
        return
    if rules_changed:
        task.track_awaits_dispatch = True
        run.track_note = (
            f"The Project's rules changed while the Gate waited, so your Answer did not approve "
            f"what they now give. The Task is now on the {track} Track: Dispatch it to run."
        )
        return
    db.flush()  # the ending Run is Completed before the next begins
    pick = track_workflow.resolve(task, project, ctx.validation_context(db))
    if pick.workflow_id is None:
        return  # the Card shows why
    workflow = ctx.read_workflow(db, task, pick.workflow_id)
    assert workflow.document is not None
    approval: dict[str, Any] = {}
    if gate is not None:
        approval = {
            "approved_by_gate": gate.key,
            "approved_answer": (gate.output or {}).get("answer"),
            "approved_at": gate.finished_at,
        }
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
        **approval,
    )
    db.add(follow)
    db.flush()
    run.follow_on_run_id = follow.id
    ctx.begin_next(db, follow, task)
    if follow.state == "queued":  # git is asked once this is committed
        ctx.check_merges_after_commit(task.id)
