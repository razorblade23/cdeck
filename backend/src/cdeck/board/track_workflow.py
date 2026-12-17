"""Which Workflow `▷ Run` begins for a Task: the one its Project picked for the Task's Track, or
for Triage while it is untriaged (ADR-0026). Nothing falls back to another Workflow.
"""

from dataclasses import dataclass

from sqlmodel import Session

from cdeck.board import tracks, workflow_listing
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task, Track, pick_label
from cdeck.workflows import files
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.validation_context import ValidationContext


@dataclass
class TrackPick:
    """What `▷ Run` would begin for a Task: the Workflow picked, or why none is."""

    workflow_id: str | None = None
    workflow_name: str | None = None
    refusal_code: str | None = None
    refusal_reason: str | None = None

    def require(self) -> str:
        """The Workflow's id, or a refusal with the reason."""
        if self.workflow_id is None:
            assert self.refusal_code is not None and self.refusal_reason is not None
            raise RuleViolation(self.refusal_code, self.refusal_reason)
        return self.workflow_id


def run_fields(task: Task) -> dict[str, str | None]:
    """What a Run records of the Task's Track as it begins."""
    return {
        "track": task.track,
        "track_source": task.track_source,
        "track_reason": task.track_reason,
    }


def resolve(
    task: Task,
    project: Project,
    context: ValidationContext,
    cache: dict[str, files.WorkflowFile | None] | None = None,
    track: Track | None = None,
) -> TrackPick:
    """The Workflow for the Task's Track, with its file read now, or for `track` where one is given
    (the Track a Gate would move the Task to). `cache` shares reads between Tasks of one Project.
    """
    track = track or task.track
    if track == "human":
        return TrackPick(
            refusal_code="track_human",
            refusal_reason="This Task is on the human Track, which runs no Workflow.",
        )
    key = track or "triage"
    label = pick_label(key)
    label = label[0].upper() + label[1:]  # it begins a sentence
    pick = project.track_workflows.get(key)
    if pick is None:
        return TrackPick(
            refusal_code="track_no_pick",
            refusal_reason=f"{label} has no Workflow picked in this Project's settings.",
        )
    if cache is not None and pick in cache:
        workflow = cache[pick]
    else:
        workflow = files.read(pick, context)
        if cache is not None:
            cache[pick] = workflow
    if workflow is None or not workflow.names_project(project.name):
        why = "no longer exists" if workflow is None else f"does not name {project.name}"
        return TrackPick(
            refusal_code="track_pick_unusable",
            refusal_reason=f"{label}'s Workflow {pick!r} {why}.",
        )
    problem = workflow_listing.unusable_reason(workflow, task, project)
    if problem is not None:
        return TrackPick(
            refusal_code="track_pick_unusable",
            refusal_reason=f"{label}'s Workflow {pick!r} can't run: {problem}",
        )
    return TrackPick(workflow_id=workflow.id, workflow_name=workflow.name)


def left_out_by_triage(session: Session, project: Project, context: ValidationContext) -> list[str]:
    """The added Tracks the Project picked a Workflow for that its Triage Workflow never chooses,
    as its file lists its Tracks by hand and leaves them out. Empty where it lists none by hand,
    or there is no valid Triage pick.
    """
    if project.triage_workflow is None:
        return []
    workflow = files.read(project.triage_workflow, context)
    if workflow is None or workflow.error is not None:
        return []
    enums = files.track_value_enums(workflow.document)
    if not enums:
        return []
    listed = {name for enum in enums for name in enum}
    return [
        t.name for t in tracks.offered(session, project) if not t.built_in and t.name not in listed
    ]


def read_for(session: Session, task: Task, read_paths: ReadPathPolicy) -> TrackPick:
    project = session.get(Project, task.project_id)
    assert project is not None
    return resolve(
        task,
        project,
        workflow_listing.validation_context(session, read_paths),
    )
