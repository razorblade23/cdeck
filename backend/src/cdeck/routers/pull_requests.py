from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board import pull_requests
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import GitDep, GitHubDep, SessionDep

router = APIRouter(tags=["pull-requests"])


class PullRequestRead(BaseModel):
    """Where a Task's Pull request stands, and what the dialog that opens one starts with."""

    available: bool  # False where the action is hidden: the Project has no GitHub repo
    url: str | None  # of the open Pull request GitHub shows for the Task's branch
    disabled_reason: str | None  # why none may be opened now; None if one may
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
