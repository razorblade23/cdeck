"""The rules for a Task's Pull request (ADR-0020, ADR-0042): when one may be opened, and opening it.
Only the user opens one, by hand, and only as a draft; the same state shows whether it may be
merged, which `merging` does, by the user's press or by a Merge step. GitHub is the source of truth
for whether the branch has one; the Task keeps its link only as a cache.
"""

from dataclasses import dataclass

from sqlmodel import Session, col, select

from cdeck.board import task_numbers
from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, MergeTarget, deleted_by_hand
from cdeck.github import GitHub, GitHubError
from cdeck.workflows import occupancy
from cdeck.workflows.combining import completed_combine, entries, entry_text
from cdeck.workflows.models import ATTEMPT_STEP_TYPES, UNFINISHED_RUN_STATES, Run, Step
from cdeck.workflows.occupancy import unfinished_task_ids


@dataclass(frozen=True)
class PullRequestState:
    """Whether a Task's Pull request may be opened, with what the dialog is filled with."""

    available: bool  # False for a Project with no GitHub repo, where the action is hidden
    url: str | None  # of the open Pull request GitHub shows for its branch
    disabled_reason: str | None  # why none may be opened or merged now, in words; None if so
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
    if not found.state.available or found.repo is None:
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
class Standing:
    """What the board says of a Task's Pull request, read before GitHub or git is asked."""

    repo: str | None
    branch: str | None
    worktree: str | None
    title: str
    body: str
    has_unfinished_run: bool
    has_stopping_step: bool
    merge_method: str = "merge"  # the Project's


def read_standing(db: Session, task_id: int, own_run: int | None = None) -> Standing:
    """Read what the rules for a Task's Pull request need of the board, and end the transaction:
    no transaction stays open while GitHub or git is asked.

    `own_run` is the id of a Run that is the one asking, a Merge step's own, which then does not
    count as an unfinished Run that stands in the way. Any other unfinished Run still does.
    """
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    standing = Standing(
        project.github_repo,
        task.worktree_branch,
        task.worktree_path,
        task.title,
        _default_body(db, task),
        _has_unfinished_run(db, task_id, own_run),
        occupancy.has_stopping_step(db, task_id),
        project.merge_method,
    )
    db.commit()
    return standing


def _has_unfinished_run(db: Session, task_id: int, own_run: int | None) -> bool:
    if own_run is None:
        return task_id in unfinished_task_ids(db)
    query = select(Run.id).where(
        Run.task_id == task_id, col(Run.state).in_(UNFINISHED_RUN_STATES), Run.id != own_run
    )
    return db.exec(query).first() is not None


WORKTREE_GONE = "The Worktree of this Task is gone."
NO_BRANCH = "This Task has no Worktree branch to open a Pull request from."


def board_reason(standing: Standing) -> str | None:
    """Why a Pull request may not be opened or merged for the Task now, as far as cdeck knows
    without asking git, in words; None if nothing here forbids it.
    """
    if standing.branch is None or standing.worktree is None:
        return NO_BRANCH
    if standing.has_unfinished_run:
        return "This Task has an unfinished Run: wait for it to end."
    if standing.has_stopping_step:  # its Agent may still be committing to the branch
        return "A cancelled Agent step on this Task is still stopping: wait for it to stop."
    return None


def reason_and_warning(git: Git, standing: Standing) -> tuple[str | None, str | None]:
    """Why a Pull request may not be opened or merged for the Task now, in words, if so, and what
    is in the Worktree that it will not hold. Holds for opening a draft and for Merge by hand, with
    or without a Pull request already open. Asks git.
    """
    worktree, branch = standing.worktree, standing.branch
    if branch is None or worktree is None:
        return NO_BRANCH, None
    if deleted_by_hand(worktree):
        return WORKTREE_GONE, None
    if (reason := board_reason(standing)) is not None:
        return reason, None
    try:
        ahead = git.commits_ahead_of_default(worktree, branch)
    except GitError as error:
        return f"Could not tell whether the branch has new commits: {error}", None
    unfinished = git.unfinished_work(worktree)
    if ahead == 0:
        # A state that can't be checked says nothing of uncommitted work.
        if unfinished is None or unfinished.startswith("its state can't be checked"):
            return "The branch has no commits that the default branch lacks.", None
        # Work left uncommitted reads as "no changes made", so say what is really the matter.
        return (
            "The branch has no commits yet, and the Worktree's work is not committed: "
            f"{unfinished.rstrip('.')}. Commit it to "
            f"{'open a Pull request' if standing.repo is not None else 'merge it'}.",
            None,
        )
    if unfinished is not None:
        what = "The Pull request" if standing.repo is not None else "The merge"
        return None, f"{what} will not hold all of the Worktree's work: {unfinished}"
    return None, None


def local_merge_reason(
    git: Git, standing: Standing
) -> tuple[str | None, str | None, MergeTarget | None]:
    """For a Standing with no GitHub repo (ADR-0050): why its branch may not have a Local merge
    now, in words, if so; what is in the Worktree that the merge will not hold; and the target the
    merge goes into, where it may be had. The Pull request section and the Merge dialog both ask
    this, so that they say the same. Asks git.
    """
    reason, warning = reason_and_warning(git, standing)
    if reason is not None:
        return reason, None, None
    assert standing.worktree is not None and standing.branch is not None
    try:
        target = git.merge_target(standing.worktree, standing.branch)
    except GitError as error:
        return str(error), None, None
    return None, warning, target


@dataclass(frozen=True)
class _Assessment:
    state: PullRequestState
    repo: str | None = None
    branch: str | None = None
    worktree: str | None = None


def _assess(db: Session, git: Git, github: GitHub, task_id: int) -> _Assessment:
    standing = read_standing(db, task_id)
    repo, branch, worktree = standing.repo, standing.branch, standing.worktree
    title, body = standing.title, standing.body

    def state(url=None, reason=None, warning=None) -> _Assessment:
        shown = PullRequestState(True, url, reason, warning, title, body)
        return _Assessment(shown, repo, branch, worktree)

    if repo is None:
        # A Local merge (ADR-0050) is offered for a Task with a branch, but no Pull request.
        if branch is None or worktree is None:
            return _Assessment(PullRequestState(False, None, None, None, title, body))
        reason, warning, _ = local_merge_reason(git, standing)
        return _Assessment(PullRequestState(True, None, reason, warning, title, body))
    if branch is None or worktree is None:
        return state(reason=NO_BRANCH)
    try:
        existing = github.open_pull_request(repo, branch)
    except GitHubError as error:
        raise UpstreamFailure(
            "github_unavailable", f"Could not ask GitHub about the branch {branch}: {error}"
        ) from error
    _remember(db, task_id, existing)
    reason, warning = reason_and_warning(git, standing)
    return state(url=existing, reason=reason, warning=warning)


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
    For a Parent Task whose latest Run has a Completed Combine step (ADR-0029), the Issues of the
    combined Child Tasks, where they have any, are closed too and the Child Tasks listed, with
    those left out under "Not included". The Conflicts an Agent resolved, if any, follow with
    their files (ADR-0038).
    """
    combine = task_numbers.numbered(db, completed_combine(db, task.id))  # an older one has none
    closes = [task.issue_number] if task.issue_number is not None else []
    parts = []
    if combine is not None:
        combined = entries(combine.get("combined"))
        left_out = entries(combine.get("left_out"))
        closes += [e["issue_number"] for e in combined if isinstance(e.get("issue_number"), int)]
    if closes:
        parts.append("\n".join(f"Closes #{number}" for number in closes))
    if combine is not None:
        if combined:
            parts.append(_titles("Combined Child Tasks", combined))
        if left_out:
            parts.append(_titles("Not included", left_out))
        if resolved := entries(combine.get("resolved")):
            parts.append(
                "\n".join(["Conflicts resolved by an Agent:", *map(_resolution, resolved)])
            )
    if (summary := _last_summary(db, task.id)) is not None:
        parts.append(summary)
    return "\n\n".join(parts)


def _titles(heading: str, listed: list[dict]) -> str:
    return "\n".join([f"{heading}:", *(f"- {text}" for e in listed if (text := entry_text(e)))])


def _resolution(entry: dict) -> str:
    """One Conflict. The names are written as code, so that GitHub links or mentions none."""
    others = entry.get("other_files")
    return f"- `{entry['child_branch']}` onto `{entry['branch']}`: {_as_code(entry['files'])}" + (
        f"; also changed {_as_code(others)}" if others else ""
    )


def _as_code(names: list[str]) -> str:
    return ", ".join(f"`{name}`" for name in names)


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
