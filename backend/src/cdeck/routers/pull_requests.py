from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel

from cdeck.board import merging, pull_requests
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import (
    ChangedDep,
    GitDep,
    GitHubDep,
    RunsDep,
    SessionDep,
    SessionHostDep,
)

router = APIRouter(tags=["pull-requests"])


class PullRequestRead(BaseModel):
    """Where a Task's Pull request stands, and what the dialog that opens one starts with."""

    available: bool  # False where the action is hidden: the Project has no GitHub repo
    url: str | None  # of the open Pull request GitHub shows for the Task's branch
    # Why none may be opened, or merged, now; None if one may. Said even where one is open.
    disabled_reason: str | None
    warning: str | None  # of work in the Worktree that the Pull request won't hold
    title: str
    body: str


class PullRequestOpen(BaseModel):
    title: str
    body: str = ""


@router.get("/tasks/{task_id}/pull-request", response_model=PullRequestRead)
def read_pull_request(task_id: int, session: SessionDep, git: GitDep, github: GitHubDep):
    """Whether the Task may be given a Pull request, and its link if GitHub shows one."""
    state = pull_requests.read_pull_request(session, git, github, task_id)
    return PullRequestRead(**state.__dict__)


@router.post(
    "/tasks/{task_id}/pull-request",
    response_model=PullRequestRead,
    dependencies=[user_only("open a Pull request")],
)
def open_pull_request(
    task_id: int, body: PullRequestOpen, session: SessionDep, git: GitDep, github: GitHubDep
):
    """Push the Task's branch and open a draft Pull request from it, which only the user does."""
    state = pull_requests.open_pull_request(session, git, github, task_id, body.title, body.body)
    return PullRequestRead(**state.__dict__)


class FindingRead(BaseModel):
    code: str
    message: str
    refuses: bool  # a press of Merge is refused (button disabled); otherwise a warning


class MergeAssessmentRead(BaseModel):
    """What the Merge dialog shows: findings, the checks, the methods, and what to fill in."""

    available: bool  # False where the action is hidden: no GitHub repo and no branch to merge
    title: str
    body: str
    head: str | None  # the commit assessed; sent back as `expected_head`
    pull_request_url: str | None  # of the open Pull request, which keeps its own title and body
    pull_request_draft: bool | None
    merged_url: str | None  # the Pull request GitHub merged from this head already
    checks: str | None  # none, running, passed or failed; None with no Pull request or unread
    checks_unread: bool
    methods: list[str]
    default_method: str
    findings: list[FindingRead]
    refusal: str | None  # the words of the finding that refuses a press
    local: bool  # no GitHub repo: Merge merges with git, with no title, checks or method
    target_branch: str | None  # the branch a local merge goes into
    pushes: bool  # a local merge is pushed to `origin`
    remote_host: str | None  # the host of `origin`, where a local merge is pushed to it


class MergeRequest(BaseModel):
    title: str = ""
    body: str = ""
    method: str | None = None  # none for a Local merge
    expected_head: str


class MergeRead(BaseModel):
    url: str | None  # of the Pull request; None for a Local merge
    head: str
    method: str
    merge_commit: str | None
    finished: bool  # the Task is in Done
    note: str | None  # in words, when it is not
    target_branch: str | None = None  # the branch a Local merge went into
    pushed: bool = False  # to `origin`


@router.get("/tasks/{task_id}/merge", response_model=MergeAssessmentRead)
def assess_merge(
    task_id: int, session: SessionDep, git: GitDep, github: GitHubDep, host: SessionHostDep
):
    """Look at the Task's branch for the Merge dialog. Writes nothing."""
    found = merging.assess(session, git, github, task_id, host=host)
    refusal = merging.press_refusal(found)
    return MergeAssessmentRead(
        available=found.available,
        title=found.title,
        body=found.body,
        head=found.head,
        pull_request_url=found.pull_request.url if found.pull_request else None,
        pull_request_draft=found.pull_request.draft if found.pull_request else None,
        merged_url=found.merged.url if found.merged else None,
        checks=found.checks.state if found.checks else None,
        checks_unread=found.checks_unread,
        methods=list(found.methods),
        default_method=found.default_method,
        findings=[
            FindingRead(code=f.code, message=f.message, refuses=f.code in merging.PRESS_REFUSES)
            for f in found.findings
        ],
        refusal=refusal.message if refusal else None,
        local=found.local,
        target_branch=found.target,
        pushes=found.pushes,
        remote_host=found.remote_host,
    )


@router.post(
    "/tasks/{task_id}/merge", response_model=MergeRead, dependencies=[user_only("Merge a Task")]
)
def merge_task(
    task_id: int,
    body: MergeRequest,
    session: SessionDep,
    git: GitDep,
    github: GitHubDep,
    host: SessionHostDep,
    changed: ChangedDep,
    runs: RunsDep,
    background: BackgroundTasks,
):
    """Merge the Task's Pull request, opening or readying it first, or with git where the Project
    has no GitHub repo, then finish the Task and have the Queue looked at again, so that a Run
    that waited for it begins at once.
    """
    outcome = merging.merge_by_hand(
        session,
        git,
        github,
        host,
        changed,
        task_id,
        title=body.title,
        body=body.body,
        method=body.method,
        expected_head=body.expected_head,
    )
    changed()
    background.add_task(runs.look)
    return MergeRead(**outcome.__dict__)
