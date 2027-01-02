import time
from typing import Literal

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel

from cdeck.board import background_merge, merge_progress, merging, pull_requests
from cdeck.board.errors import RuleViolation
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.changes import publishes_itself
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import (
    ChangedDep,
    GitDep,
    GitHubDep,
    RunsDep,
    SessionDep,
    SessionHostDep,
)
from cdeck.workflows import readiness, resolve_run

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
    merge_progress.refuse_while_merging(session, task_id)
    state = pull_requests.open_pull_request(session, git, github, task_id, body.title, body.body)
    return PullRequestRead(**state.__dict__)


class FindingRead(BaseModel):
    code: str
    message: str
    refuses: bool  # a press of Merge is refused (button disabled); otherwise a warning


class ResolveOfferRead(BaseModel):
    """Whether **Let an Agent resolve it** is offered for a branch that conflicts (ADR-0068)."""

    offered: bool
    reason: str | None  # a stable code for why not
    message: str | None  # and the words for it


class ResolveRead(BaseModel):
    run_id: int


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
    waits_for_checks: bool  # a press waits for the checks before it merges (ADR-0086)
    target_branch: str | None  # the branch a local merge goes into
    pushes: bool  # a local merge is pushed to `origin`
    remote_host: str | None  # the host of `origin`, where a local merge is pushed to it
    resolve: ResolveOfferRead | None  # None where the branch does not conflict
    # Whether the head was tested, where the branch holds a Resolution the default branch lacks
    # (ADR-0068); None where it holds none.
    resolution_tested: bool | None
    # Whether the Task's latest Run is ready to merge (ADR-0073); None where nothing is known.
    readiness: readiness.ReadinessRead | None


class MergeRequest(BaseModel):
    title: str = ""
    body: str = ""
    method: str | None = None  # none for a Local merge
    expected_head: str
    new_pull_request: bool = False  # the dialog showed that one is opened, so it needs a title
    skip_checks: bool | None = None  # merge without waiting for checks; omitted, the press waits


class MergeRead(BaseModel):
    url: str | None  # of the Pull request; None for a Local merge
    head: str
    method: str
    merge_commit: str | None
    finished: bool  # the Task is in Done
    note: str | None  # in words, when it is not
    target_branch: str | None = None  # the branch a Local merge went into
    pushed: bool = False  # to `origin`


class MergeProgressRead(BaseModel):
    """Where the latest press of Merge on a Task stands, as far as the server remembers."""

    state: Literal["none", "working", "failed", "merged"]
    seconds: int = 0  # since a working merge began
    waiting_seconds: int | None = None  # since it began to wait for checks; None unless it waits
    # What a working merge does, once it has looked at the branch.
    mode: Literal["finish", "merge-local", "merge-open", "merge-new"] | None = None
    draft: bool = False
    target_branch: str | None = None  # of a Local merge
    pushes: bool = False
    reason: str | None = None  # of a failure: a stable code
    message: str | None = None  # and the words for it
    result: MergeRead | None = None  # of a merge that went through


def _progress(session: SessionDep, task_id: int) -> MergeProgressRead:
    task = get_task(session, task_id)
    found = merge_progress.of(session.get_bind()).get(task)
    if found is None:
        return MergeProgressRead(state="none")
    result = None
    if found.result is not None:
        result = MergeRead(**found.result.__dict__)
        if task.column == "done":  # finished since, as by a Sync
            result.finished, result.note = True, None
    return MergeProgressRead(
        state=found.state,
        seconds=int(time.monotonic() - found.began) if found.state == "working" else 0,
        waiting_seconds=int(time.monotonic() - found.waiting_since)
        if found.state == "working" and found.waiting_since is not None
        else None,
        mode=found.mode,
        draft=found.draft,
        target_branch=found.target_branch,
        pushes=found.pushes,
        reason=found.reason,
        message=found.message,
        result=result,
    )


@router.get("/tasks/{task_id}/merge/progress", response_model=MergeProgressRead)
def read_merge_progress(task_id: int, session: SessionDep):
    """How the Task's merge is going. Asks neither GitHub nor git, and writes nothing."""
    return _progress(session, task_id)


@router.get("/tasks/{task_id}/merge", response_model=MergeAssessmentRead)
def assess_merge(
    task_id: int, session: SessionDep, git: GitDep, github: GitHubDep, host: SessionHostDep
):
    """Look at the Task's branch for the Merge dialog. Writes nothing."""
    found = merging.assess(session, git, github, task_id, host=host)
    offer = resolve_run.offer(session, git, host, task_id, found)
    if offer is not None and offer.offered:
        found = merging.offering_an_agent(found)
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
        waits_for_checks=found.repo is not None
        and found.merged is None
        and get_project(session, get_task(session, task_id).project_id).wait_for_checks,
        target_branch=found.target,
        pushes=found.pushes,
        remote_host=found.remote_host,
        resolve=None
        if offer is None
        else ResolveOfferRead(offered=offer.offered, reason=offer.reason, message=offer.message),
        resolution_tested=resolve_run.tested(session, git, task_id, found),
        readiness=readiness.of_task(session, git, task_id),
    )


@router.post(
    "/tasks/{task_id}/merge/resolve",
    response_model=ResolveRead,
    status_code=201,
    dependencies=[user_only("Let an Agent resolve a Conflict")],
)
def resolve_conflict(
    task_id: int,
    session: SessionDep,
    git: GitDep,
    github: GitHubDep,
    host: SessionHostDep,
    runs: RunsDep,
    background: BackgroundTasks,
):
    """Begin a Run that has an Agent resolve the Task branch's Conflict with the default branch, and
    tests the result. It pushes and merges nothing.
    """
    merge_progress.refuse_run_while_merging(session, task_id)
    run_id = resolve_run.begin(runs, session, git, github, host, task_id)
    background.add_task(runs.look)
    return ResolveRead(run_id=run_id)


@router.post(
    "/tasks/{task_id}/merge",
    response_model=MergeProgressRead,
    status_code=202,
    dependencies=[user_only("Merge a Task"), Depends(publishes_itself)],
)
def merge_task(
    task_id: int,
    body: MergeRequest,
    request: Request,
    session: SessionDep,
    git: GitDep,
    github: GitHubDep,
    host: SessionHostDep,
    changed: ChangedDep,
    runs: RunsDep,
    background: BackgroundTasks,
):
    """Start merging the Task's Pull request, opening or readying it first, or merging with git
    where the Project has no GitHub repo, and answer at once: the merge is carried out after, and
    `/merge/progress` says how it goes. A refusal that can be told at once is the answer instead.
    """
    project_id = background_merge.accept(
        session,
        git,
        task_id,
        title=body.title,
        method=body.method,
        expected_head=body.expected_head,
        new_pull_request=body.new_pull_request,
    )
    engine = session.get_bind()
    pacing, stopping = request.app.state.merge_pacing, request.app.state.stopping

    def carry_out() -> None:
        background_merge.carry_out(
            engine,
            git,
            github,
            host,
            changed,
            task_id,
            title=body.title,
            body=body.body,
            method=body.method,
            expected_head=body.expected_head,
            skip_checks=bool(body.skip_checks),
            pacing=pacing,
            stopping=stopping,
        )
        # So that a Run that waited for the Task begins at once, and one a Trigger began while
        # the merge held the Task is not left waiting for a Sync.
        runs.look()
        runs.begin_triggered(project_id)

    async def merge() -> None:
        # A merge may wait an hour for its checks: on a thread of its own, so that waiting merges
        # never use up the threads that answer requests.
        await to_thread.run_sync(carry_out, limiter=CapacityLimiter(1))

    background.add_task(merge)
    changed()
    progress = _progress(session, task_id)
    session.commit()  # the request's session lives as long as the merge does
    return progress


@router.post(
    "/tasks/{task_id}/merge/stop",
    response_model=MergeProgressRead,
    dependencies=[user_only("stop a waiting merge")],
)
def stop_waiting(task_id: int, session: SessionDep):
    """**Stop waiting**: end a merge that waits for checks, merging nothing. The Pull request stays
    open. Refused once the merge itself has begun.
    """
    get_task(session, task_id)
    if not merge_progress.of(session.get_bind()).stop(task_id):
        raise RuleViolation(
            "merge_not_waiting", "No merge of this Task is waiting for checks.", task_id=task_id
        )
    return _progress(session, task_id)
