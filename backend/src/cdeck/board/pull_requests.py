"""The rules for a Task's Pull request (ADR-0020): when one may be opened, and opening it. Only the
user opens one, by hand, and only as a draft. GitHub is the source of truth for whether the branch
has one; the Task keeps its link only as a cache.
"""

from dataclasses import dataclass

from sqlmodel import Session, col, select

from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, deleted_by_hand
from cdeck.github import GitHub, GitHubError
from cdeck.workflows import occupancy
from cdeck.workflows.models import ATTEMPT_STEP_TYPES, Run, Step
from cdeck.workflows.runs import unfinished_task_ids


@dataclass(frozen=True)
class PullRequestState:
    """Whether a Task's Pull request may be opened, with what the dialog is filled with."""

    available: bool  # False for a Project with no GitHub repo, where the action is hidden
    url: str | None  # of the open Pull request GitHub shows for its branch
    disabled_reason: str | None  # why none may be opened now, in words; None if one may
    warning: str | None  # what is in the Worktree that the Pull request will not hold
    title: str
    body: str


def read_pull_request(db: Session, git: Git, github: GitHub, task_id: int) -> PullRequestState:
    """What the Task's Pull request stands at, asking GitHub whether its branch already has one,
    and the cached link is brought in line with the answer.
    """
    return _assess(db, git, github, task_id).state


def open_pull_request(
    db: Session, git: Git, github: GitHub, task_id: int, title: str, body: str
) -> PullRequestState:
    """Push the Task's branch, unchanged, and open a draft Pull request from it against the
    default branch. If the branch already has an open one, that is shown and none is made.
    """
    title = title.strip()
    if not title:
        raise InvalidInput("pull_request_title_missing", "A Pull request needs a title.")
    found = _assess(db, git, github, task_id)
    if not found.state.available:
        raise RuleViolation(
            "project_without_repo", "This Task's Project has no GitHub repo.", task_id=task_id
        )
    if found.state.url is not None:
        return found.state
    if found.state.disabled_reason is not None:
        raise RuleViolation(
            "pull_request_unavailable", found.state.disabled_reason, task_id=task_id
        )
    assert found.repo is not None and found.branch is not None and found.worktree is not None
    try:
        git.push_branch(found.worktree, found.branch)
    except GitError as error:
        raise RuleViolation(
            "push_failed",
            f"Could not push the branch {found.branch}, so no Pull request was opened: {error}",
            task_id=task_id,
        ) from error
    try:
        url = github.create_draft_pull_request(found.repo, found.branch, title, body)
    except GitHubError as error:
        raise UpstreamFailure(
            "github_unavailable",
            f"The branch {found.branch} was pushed, but its Pull request was not opened: {error}",
        ) from error
    _remember(db, task_id, url)
    return PullRequestState(True, url, None, found.state.warning, title, body)


@dataclass(frozen=True)
class _Assessment:
    state: PullRequestState
    repo: str | None = None
    branch: str | None = None
    worktree: str | None = None


def _assess(db: Session, git: Git, github: GitHub, task_id: int) -> _Assessment:
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    repo, branch, worktree = project.github_repo, task.worktree_branch, task.worktree_path
    title, body = task.title, _default_body(db, task)
    has_unfinished_run = task_id in unfinished_task_ids(db)
    has_stopping_step = occupancy.has_stopping_step(db, task_id)
    db.commit()  # no transaction stays open while GitHub or git is asked

    def state(url=None, reason=None, warning=None) -> _Assessment:
        shown = PullRequestState(True, url, reason, warning, title, body)
        return _Assessment(shown, repo, branch, worktree)

    if repo is None:
        return _Assessment(PullRequestState(False, None, None, None, title, body))
    if branch is None or worktree is None:
        return state(reason="This Task has no Worktree branch to open a Pull request from.")
    try:
        existing = github.open_pull_request(repo, branch)
    except GitHubError as error:
        raise UpstreamFailure(
            "github_unavailable", f"Could not ask GitHub about the branch {branch}: {error}"
        ) from error
    _remember(db, task_id, existing)
    if existing is not None:
        return state(url=existing)
    if deleted_by_hand(worktree):
        return state(reason="The Worktree of this Task is gone.")
    if has_unfinished_run:
        return state(reason="This Task has an unfinished Run: wait for it to end.")
    if has_stopping_step:  # its Agent may still be committing to the branch
        return state(
            reason="A cancelled Agent step on this Task is still stopping: wait for it to stop."
        )
    try:
        ahead = git.commits_ahead_of_default(worktree, branch)
    except GitError as error:
        return state(reason=f"Could not tell whether the branch has new commits: {error}")
    if ahead == 0:
        return state(reason="The branch has no commits that the default branch lacks.")
    unfinished = git.unfinished_work(worktree)
    warning = None
    if unfinished is not None:
        warning = f"The Pull request will not hold all of the Worktree's work: {unfinished}"
    return state(warning=warning)


def _remember(db: Session, task_id: int, url: str | None) -> None:
    """Keep the link, or none, as the Task's cache of its Pull request."""
    lock_out_other_changes(db)
    task = db.get(Task, task_id)
    if task is not None and task.pull_request_url != url:
        task.pull_request_url = url
        db.add(task)
    db.commit()


def _default_body(db: Session, task: Task) -> str:
    """`Closes #N` for a Linked Task, then the summary the last Agent step's output has, if any.
    For a Parent Task whose latest Run has a Completed Combine step (ADR-0029), the combined
    Sub-issues are closed too and listed, with those left out under "Not included".
    """
    combine = _completed_combine(db, task.id)
    closes = [task.issue_number] if task.issue_number is not None else []
    parts = []
    if combine is not None:
        combined = _entries(combine.get("combined"))
        left_out = _entries(combine.get("left_out"))
        closes += [e["issue_number"] for e in combined if isinstance(e.get("issue_number"), int)]
    if closes:
        parts.append("\n".join(f"Closes #{number}" for number in closes))
    if combine is not None:
        if combined:
            parts.append(_titles("Combined Sub-issues", combined))
        if left_out:
            parts.append(_titles("Not included", left_out))
    if (summary := _last_summary(db, task.id)) is not None:
        parts.append(summary)
    return "\n\n".join(parts)


def _completed_combine(db: Session, task_id: int) -> dict | None:
    """The output of the Combine step of the Task's latest Run, if that step succeeded."""
    run_id = db.exec(
        select(Run.id).where(Run.task_id == task_id).order_by(col(Run.id).desc())
    ).first()
    if run_id is None:
        return None
    output = db.exec(
        select(Step.output).where(
            Step.run_id == run_id, Step.type == "combine", Step.state == "succeeded"
        )
    ).first()
    return output if isinstance(output, dict) else None


def _entries(value: object) -> list[dict]:
    return [e for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def _titles(heading: str, entries: list[dict]) -> str:
    return "\n".join([f"{heading}:", *(f"- {e.get('title', '')}" for e in entries)])


def _last_summary(db: Session, task_id: int) -> str | None:
    """The `summary` of the output of the Task's latest Agent step that has one as text."""
    query = (
        select(Step.output)
        .join(Run, col(Run.id) == Step.run_id)
        .where(
            Run.task_id == task_id,
            col(Step.type).in_(ATTEMPT_STEP_TYPES),
            col(Step.output).is_not(None),
        )
        .order_by(col(Step.id).desc())
    )
    for output in db.exec(query):
        summary = output.get("summary") if isinstance(output, dict) else None
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
        return None  # the last Agent step is the one asked
    return None
