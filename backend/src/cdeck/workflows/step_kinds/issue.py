"""The Issue Step kind (ADR-0010, ADR-0056): posting a Comment on the Task's GitHub Issue."""

from sqlmodel import Session, select

from cdeck.board.models import Project, Task
from cdeck.github import GitHubError
from cdeck.workflows import moved_issue_keys, rendering
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import AgentSteps, RunEnded
from cdeck.workflows.run_lookup import definition_of
from cdeck.workflows.step_kinds.kind import LookedAtKind
from cdeck.workflows.step_kinds.progress import Done, Failed


def comment_marker(run: Run, key: str) -> str:
    """What tells the Comment of this Run's Step from any other's. A Run's id is given out again
    once it is deleted, so its creation time is part of it.
    """
    # Without a zone: SQLite hands the time back without one.
    created = run.created_at.replace(tzinfo=None).isoformat(timespec="microseconds")
    return f"<!-- cdeck run={run.id} step={key} created={created} -->"


def comment_body(text: str, run_id: int | None, key: str, marker: str) -> str:
    """The Comment as posted: the step's text with no HTML comment of its own (which could forge
    a marker) and no `@` that would notify anybody, then a visible line and the hidden marker.
    """
    text = rendering.HTML_COMMENT.sub("", text).replace("@", "@\u200b").strip()
    return f"{text}\n\n_Posted by cdeck (Run {run_id}, step {key})._\n{marker}"


def carry_out(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """Post the Issue step's Comment to GitHub, then carry the Run on or fail it. Whether
    anything changed.

    A step caught halfway by a restart is run again, which is safe: the Comment is posted only
    if its marker is not on the Issue yet. A step of a file from before an Issue step only
    commented fails, writing nothing, with what a Task step is to say in its place.
    """
    definition = definition_of(run, step.key)
    look = ctx.begin_look(step)
    steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
    task = db.get(Task, run.task_id)
    project = db.get(Project, task.project_id) if task else None
    repo = project.github_repo if project else None
    failure: tuple[str, str | None] | None = None
    comment = None
    if (moved := moved_issue_keys.explanation(definition)) is not None:
        failure = ("issue_step_moved", moved)
    else:
        try:
            comment = rendering.render(definition["comment"], ctx.values(db, run, steps))
        except rendering.RenderError as error:
            failure = ("prompt_not_rendered", str(error))
    if failure is None and (
        task is None
        or repo is None
        or ctx.github is None
        or run.issue_number is None
        or task.issue_number != run.issue_number
        or task.issue_state != "open"
    ):
        failure = ("issue_not_writable", None)
    wrote = False
    if failure is None:
        assert repo is not None and run.issue_number is not None and comment is not None
        assert ctx.github is not None
        run_id, number, marker = run.id, run.issue_number, comment_marker(run, step.key)
        db.commit()  # no transaction stays open while GitHub is written to
        try:
            wrote = True
            ctx.comment_on_issue(repo, number, run_id, step.key, comment, marker, look)
        except RunEnded:  # cancelled meanwhile: nothing further is written
            # Nor is the Step settled, even if the Run has been Retried since: it was not
            # written whole, so a later look carries it out.
            return False
        except GitHubError as error:
            failure = ("github_failed", str(error))
    if not ctx.relock(db, run, step, look):
        return False
    ctx.settle(db, run, step, Failed(*failure) if failure is not None else Done())
    ctx.commit(db)
    if wrote and project is not None:
        assert project.id is not None
        ctx.sync_project(project.id)
    return True


class IssueKind(LookedAtKind):
    type = "issue"
    group = "Record"

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        return carry_out(ctx, db, run, step)


ISSUE = IssueKind()
