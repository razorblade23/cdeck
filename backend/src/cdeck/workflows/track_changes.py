"""Track changes (ADR-0026, ADR-0043): what a Step's `track` gives, the Gate cdeck adds for a move
that needs your go, and setting the Task's Track and beginning the Run the Project picks for it.

Free functions that take the `Runs` instance, as in `run_children`.
"""

from typing import TYPE_CHECKING, Any, cast

from sqlmodel import Session, select

from cdeck.board import track_workflow, tracks
from cdeck.board.models import Task, Track, TrackSource, utcnow
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.workflows import files, rendering
from cdeck.workflows.models import Run, Step

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs


def track_change(track: dict[str, Any] | None, output: Any) -> tuple[Track, str] | None:
    """The Track and reason an output gives by the step's `track`, or None if it gives none."""
    from cdeck.workflows.runs import matching_field  # here: `runs` imports this module

    if not track or matching_field(track["when"], output) is None:
        return None
    # The file's `enum` for the value is held to Tracks when the file is read.
    named = cast(Track, rendering.as_text(output[track["value"]]))
    reason = rendering.as_text(output[track["reason"]])
    # `overlaps` is an advisory hint: it only adds to the reason, never changes the Track.
    numbers = output.get(track["overlaps"]) if "overlaps" in track else None
    if isinstance(numbers, list):
        seen = list(dict.fromkeys(n for n in numbers if isinstance(n, int)))
        if seen:
            reason = f"{reason.rstrip()} Overlaps open {', '.join(f'#{n}' for n in seen)}."
    return named, reason


def offering_tracks(schema: dict[str, Any] | None, track: dict[str, Any] | None, names: list[str]):
    """The step's `output` schema as an Attempt is given it: the field its `track.value` names
    holds only the Tracks `names` (ADR-0043). A hand-written `enum` keeps its order, less any
    Track removed since; a text field without one is given them all.
    """
    if not schema or not track or track.get("value") not in schema.get("properties", {}):
        return schema
    field = dict(schema["properties"][track["value"]])
    if isinstance(field.get("enum"), list):
        kept = [v for v in field["enum"] if rendering.as_text(v) in names]
        field["enum"] = kept or names
    else:
        field["enum"] = list(names)
    return {**schema, "properties": {**schema["properties"], track["value"]: field}}


def change_track(
    runs: "Runs",
    db: Session,
    run: Run,
    step: Step,
    change: tuple[Track, str],
    *,
    local: bool = False,
) -> None:
    """Apply the Track change that the output of the Step the Run is at named (ADR-0026). A
    move up, and any change that would begin a Run from a Run whose Approval was carried over,
    holds the Run At a Gate that cdeck adds; any other change ends the Run Completed at once,
    with every later Step Skipped, and begins the Project's pick for the new Track as a new Run
    on the ending Run's Approval. Where a Step had an Attempt on a local Backend (`local`), the
    Track is set but the Approval does not pass on and no Run begins (ADR-0028); a move up
    still waits At the Gate, whose `go` is your own Approval.
    """
    from cdeck.workflows.runs import last_attempt  # here: `runs` imports this module

    track, reason = change
    task = get_task(db, run.task_id)
    before = task.track
    known = tracks.list_tracks(db)
    if track not in {t.name for t in known}:
        # Removed from Settings while the step worked: the step can be retried.
        assert step.id is not None
        if (last := last_attempt(db, step.id)) is not None:
            last.state, last.reason = "failed", "track_removed"
        message = f"The Track {track} was removed while this Run worked. Retry the step."
        runs._fail_step(run, step, "track_removed", message)
        return
    if track != before and track != "human" and _needs_go(run, known, before, track, local):
        _wait_for_go(runs, db, run, task, track, reason)
        return
    run.track_to, run.track_to_reason = track, reason
    _end_run_at_step(runs, db, run)
    if track != before:
        _set_track(runs, db, run, task, track, reason, local=local)


def _needs_go(
    run: Run,
    known: list[tracks.TrackEntry],
    before: Track | None,
    track: Track,
    local: bool = False,
) -> bool:
    """Whether the change needs the user's go: a move up, to or from an added Track apart from
    the size order (ADR-0043), or one by a Run begun by an Approval that was carried over (it
    has none of its own) that would begin another Run.
    """
    carried = run.carried_from_run_id is not None and run.approved_by_gate is None
    if local:
        carried = False  # nothing begins from a local Track, so there is no Approval to guard
    return tracks.move_needs_go(known, before, track) or carried


def _end_run_at_step(runs: "Runs", db: Session, run: Run) -> None:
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


def _wait_for_go(
    runs: "Runs", db: Session, run: Run, task: Task, track: Track, reason: str
) -> None:
    """Hold the Run At the Gate cdeck records itself, which is in no file: it shows the old
    Track, the new one, the reason and the Workflow that would run, and answers `go` or `no`.
    The Run's copy of the file is not edited.
    """
    # here, and not at the top: `runs` imports this module
    from cdeck.workflows.runs import TRACK_GATE_KEY, TRACK_GO, TRACK_NO

    assert run.id is not None
    project = get_project(db, task.project_id)
    found = track_workflow.resolve(task, project, runs._validation_context(db), track=track)
    workflow = found.workflow_name or f"none ({found.refusal_reason})"
    message = (
        f"Move the Task from {task.track or 'untriaged'} to {track}? "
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
                "from_track": task.track,
                "to_track": track,
                "reason": reason,
                "workflow_name": found.workflow_name,
            },
        },
    )
    db.add(step)
    run.track_to, run.track_to_reason = track, reason
    runs._wait_at_gate(db, run, step)


def settle_track_gate(runs: "Runs", db: Session, run: Run, step: Step) -> None:
    """Carry the Run on after the Answer to its Track Gate: `go` changes the Track and begins
    the follow-on Run approved by it, `no` leaves the Track; the Run is Completed either way.
    """
    from cdeck.workflows.runs import TRACK_GO  # here: `runs` imports this module

    task = get_task(db, run.task_id)
    _end_run_at_step(runs, db, run)
    assert run.track_to is not None and run.track_to_reason is not None
    if (step.output or {}).get("answer") == TRACK_GO:
        _set_track(runs, db, run, task, run.track_to, run.track_to_reason, step)
    else:
        run.track_note = f"You answered no, so the Track stays {task.track or 'untriaged'}."


def _set_track(
    runs: "Runs",
    db: Session,
    run: Run,
    task: Task,
    track: Track,
    reason: str,
    gate: Step | None = None,
    local: bool = False,
) -> None:
    """Set the Task's Track as the ending Run's change, then begin the Project's pick for it as
    a new Run, approved by the ending Run's Approval, or by the Answer at `gate` where one was
    given. Where `local` (a local Backend had an Attempt of the Step) and no Gate was
    answered, no Run begins: the Task waits for your Dispatch (ADR-0028).
    """
    before = task.track
    source: TrackSource = "triage" if before is None else "escalation"
    task.track, task.track_source, task.track_run_id = track, source, run.id
    task.track_reason, task.updated_at = reason, utcnow()
    task.track_awaits_dispatch = False
    db.add(task)
    if track == "human":
        runs._notify("notify", run, "The Task moved to the human Track. It needs you.")
        return
    if local and gate is None:
        task.track_awaits_dispatch = True
        run.track_note = (
            f"The {track} Track came from a local Backend, so its Approval did not pass on. "
            "It is waiting for you to Dispatch the Track's Workflow (▷ Run)."
        )
        return
    db.flush()  # the ending Run is Completed before the next begins
    project = get_project(db, task.project_id)
    found = track_workflow.resolve(task, project, runs._validation_context(db))
    if found.workflow_id is None:
        return  # the Card shows why
    workflow = runs._read_workflow(db, task, found.workflow_id)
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
        task_notes=run.task_notes,
        track=track,
        track_source=source,
        track_reason=reason,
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
    runs._begin_next(db, follow, task)
    if follow.state == "queued":  # git is asked once this is committed
        runs._what_is_due().git_checks.append(task.id)
