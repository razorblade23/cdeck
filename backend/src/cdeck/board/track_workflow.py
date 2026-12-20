"""Which Workflow `▷ Run` begins for a Task: the one of the Track the Project's rules give its
Assessment, or the Project's Triage pick while it is untriaged (ADR-0026, ADR-0061). Nothing falls
back to another Workflow.
"""

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session

from cdeck.board import workflow_listing
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project, Task
from cdeck.board.routing import HUMAN, Assessment, Routed, TrackRule, route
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


def routed(task: Task, project: Project) -> Routed | None:
    """The Track the Task has and the place of the rule that matched, worked out from the
    Project's rules now; None for an untriaged Task. A Track is never stored (ADR-0061).
    """
    assessment = task.assessment
    if assessment is None:
        return None
    return route(assessment, project.track_rules)


def run_fields(task: Task, project: Project) -> dict[str, Any]:
    """What a Run records as it begins: the Track the Task is on, the place of its rule and the
    Assessment then, so that a changed rule list never changes an Unfinished Run.
    """
    found = routed(task, project)
    assessment = task.assessment
    return {
        "track": found.track.name if found else None,
        "track_place": found.place if found else None,
        "assessment": assessment_json(assessment) if assessment else None,
        "assessment_source": task.assessment_source,
        "assessment_reason": task.assessment_reason,
    }


def assessment_json(assessment: Assessment) -> dict[str, Any]:
    return {
        "kind": assessment.kind,
        "effort": assessment.effort,
        "areas": sorted(assessment.areas),
    }


def resolve(
    task: Task,
    project: Project,
    context: ValidationContext,
    cache: dict[str, files.WorkflowFile | None] | None = None,
    rule: TrackRule | None = None,
) -> TrackPick:
    """The Workflow for the Task's Track, with its file read now, or for `rule` where one is given
    (the Track a Gate would move the Task to). `cache` shares reads between Tasks of one Project.
    """
    if rule is None:
        found = routed(task, project)
        rule = found.track if found else None
    if rule is not None and rule.workflow == HUMAN:
        return TrackPick(
            refusal_code="track_human",
            refusal_reason="This Task is on the human Track, which runs no Workflow.",
        )
    label = "Triage" if rule is None else f"The {rule.name} Track"
    pick = project.triage_workflow if rule is None else rule.workflow
    if not pick:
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


def read_for(session: Session, task: Task, read_paths: ReadPathPolicy) -> TrackPick:
    project = session.get(Project, task.project_id)
    assert project is not None
    return resolve(
        task,
        project,
        workflow_listing.validation_context(session, read_paths),
    )
