"""Which Workflows a Task is offered, and why one can't be Dispatched on it."""

from sqlmodel import Session, select

from cdeck.board.backends import backend_names
from cdeck.board.models import Project, Task
from cdeck.workflows import files
from cdeck.workflows.files import WorkflowFile
from cdeck.workflows.read_paths import ReadPathPolicy


def unusable_reason(workflow: WorkflowFile, task: Task, project: Project) -> str | None:
    """Why this Workflow can't be Dispatched on the Task, or None where it can."""
    if workflow.error is not None:
        return workflow.error
    reasons = []
    if workflow.uses_issue and task.issue_number is None:
        reasons.append("It uses the Issue, and this is a Local Task.")
    if workflow.changes_files and not project.parallel_sessions:
        reasons.append("It has a step that changes files, and Parallel Sessions are off.")
    if workflow.backends:
        # Until local running exists (ADR-0028), a Model step naming a Backend is not run, and
        # never on Claude in its place.
        reasons.append(
            f"It has a Model step on the Backend {workflow.backends[0]!r}, and cdeck can't run"
            " a step on a local Backend yet."
        )
    return " ".join(reasons) or None


def project_names(session: Session) -> set[str]:
    return set(session.exec(select(Project.name)).all())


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
        for workflow in files.read_all(project_names(session), backend_names(session), read_paths)
        if workflow.names_project(project.name)
    ]
