"""Which Workflow `▷ Run` begins for a Task: the one its Project picked for the Task's Track, or
for Triage while it is untriaged (ADR-0026). Nothing falls back to another Workflow.
"""

from dataclasses import dataclass

from sqlmodel import Session

from cdeck.board import workflow_listing
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task
from cdeck.workflows import files
from cdeck.workflows.read_paths import ReadPathPolicy


@dataclass
class TrackRun:
    """What `▷ Run` does for a Task: the Workflow it begins, or why it begins none."""

    workflow_id: str | None = None
    workflow_name: str | None = None
    blocked_code: str | None = None
    blocked_reason: str | None = None

    def require(self) -> str:
        """The Workflow's id, or a refusal with the reason."""
        if self.workflow_id is None:
            assert self.blocked_code is not None and self.blocked_reason is not None
            raise RuleViolation(self.blocked_code, self.blocked_reason)
        return self.workflow_id


def run_fields(task: Task) -> dict[str, str | None]:
    """What a Run records of the Task's Track as it begins."""
    source = {"run": "triage", "user": "override"}.get(task.track_source or "")
    return {"track": task.track, "track_source": source, "track_reason": task.track_reason}


def resolve(
    task: Task,
    project: Project,
    names: set[str],
    read_paths: ReadPathPolicy,
    cache: dict[str, files.WorkflowFile | None] | None = None,
    track: str | None = None,
) -> TrackRun:
    """The Workflow for the Task's Track, with its file read now, or for `track` where one is given
    (the Track a Gate would move the Task to). `cache` shares reads between Tasks of one Project.
    """
    track = track or task.track
    if track == "human":
        return TrackRun(
            blocked_code="track_human",
            blocked_reason="This Task is on the human Track, which runs no Workflow.",
        )
    key = track or "triage"
    label = "Triage" if track is None else f"The {track} Track"
    pick = project.track_workflows[key]
    if pick is None:
        return TrackRun(
            blocked_code="track_no_pick",
            blocked_reason=f"{label} has no Workflow picked in this Project's settings.",
        )
    if cache is not None and pick in cache:
        workflow = cache[pick]
    else:
        workflow = files.read(pick, names, read_paths)
        if cache is not None:
            cache[pick] = workflow
    if workflow is None or not workflow.names_project(project.name):
        why = "no longer exists" if workflow is None else f"does not name {project.name}"
        return TrackRun(
            blocked_code="track_pick_unusable",
            blocked_reason=f"{label}'s Workflow {pick!r} {why}.",
        )
    problem = workflow_listing.unusable_reason(workflow, task, project)
    if problem is not None:
        return TrackRun(
            blocked_code="track_pick_unusable",
            blocked_reason=f"{label}'s Workflow {pick!r} can't run: {problem}",
        )
    return TrackRun(workflow_id=workflow.id, workflow_name=workflow.name)


def read_for(session: Session, task: Task, read_paths: ReadPathPolicy) -> TrackRun:
    project = session.get(Project, task.project_id)
    assert project is not None
    return resolve(task, project, workflow_listing.project_names(session), read_paths)
