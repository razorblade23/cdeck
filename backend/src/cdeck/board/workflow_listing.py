"""Which Workflows a Task is offered, and why one can't be Dispatched on it."""

from sqlmodel import Session, select

from cdeck.board.backends import backend_names
from cdeck.board.models import Project, Task
from cdeck.board.tracks import track_names
from cdeck.workflows import files
from cdeck.workflows.files import WorkflowFile
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.validation_context import ValidationContext


def unusable_reason(workflow: WorkflowFile, task: Task, project: Project) -> str | None:
    """Why this Workflow can't be Dispatched on the Task, or None where it can."""
    if workflow.error is not None:
        return workflow.error
    reasons = []
    if workflow.has_issue_step and task.issue_number is None:
        reasons.append("It has an Issue step, which needs an Issue, and this is a Local Task.")
    if workflow.changes_files and not project.parallel_sessions:
        reasons.append("It has a step that changes files, and Parallel Sessions are off.")
    return " ".join(reasons) or None


def project_names(session: Session) -> set[str]:
    return set(session.exec(select(Project.name)).all())


def validation_context(session: Session, read_paths: ReadPathPolicy) -> ValidationContext:
    """What a Workflow file is checked against, read from the session now. Build one for each
    operation and don't keep it, so that a Project or Backend added since counts at once.
    """
    return ValidationContext(
        project_names=frozenset(project_names(session)),
        backend_names=frozenset(backend_names(session)),
        read_paths=read_paths,
        track_names=track_names(session),
    )


def workflows_for(
    session: Session, task: Task, read_paths: ReadPathPolicy
) -> list[tuple[WorkflowFile, str | None]]:
    """The Workflow files that name the Task's Project, read now, each with the reason it can't
    be Dispatched on the Task, if it can't.
    """
    project = session.get(Project, task.project_id)
    assert project is not None
    return [
        (workflow, unusable_reason(workflow, task, project))
        for workflow in files.read_all(validation_context(session, read_paths))
        if workflow.names_project(project.name)
    ]
