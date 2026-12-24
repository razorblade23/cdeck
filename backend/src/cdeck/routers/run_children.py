"""Run children on a Parent Task (ADR-0037): what it would carry out, and beginning it."""

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board.task_numbers import numbers_of
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import GitHubDep, ReadPathsDep, RunsDep, SessionDep, SessionHostDep
from cdeck.routers.runs import RunRead, _get_run, read_run
from cdeck.workflows import run_children

router = APIRouter(tags=["run-children"])


class ChildCommentRead(BaseModel):
    author: str | None
    text: str


class ChildNoteRead(BaseModel):
    author: str
    text: str


class PlannedChildRead(BaseModel):
    """A Child Task to be carried out, with its text as its Run will hold it."""

    task_id: int
    task_number: int
    issue_number: int | None
    title: str
    body: str
    comments: list[ChildCommentRead]
    notes: list[ChildNoteRead]
    labels: list[str]
    blocked_by: list[int]  # the Child Tasks of the set it builds on, by Task id
    blocked_by_numbers: list[int]  # their numbers, in the same order


class LeftOutRead(BaseModel):
    task_id: int
    task_number: int | None  # None for a Task that is gone
    title: str
    reason: str  # a code
    message: str


class OfferedWorkflowRead(BaseModel):
    id: str
    name: str
    description: str | None


class RefusalRead(BaseModel):
    reason: str
    message: str


class MergeUnavailableRead(BaseModel):
    """Why the Run can't Merge when all children are done: a code and the words for it."""

    reason: str
    message: str


class RunChildrenPlanRead(BaseModel):
    """What Run children would do now. `digest` is what beginning it must send back."""

    task_id: int
    task_number: int
    task_title: str
    children: list[PlannedChildRead]  # in the order they are carried out
    left_out: list[LeftOutRead]
    workflows: list[OfferedWorkflowRead]  # the last choice first
    refusal: RefusalRead | None
    merge_unavailable: MergeUnavailableRead | None  # None: Merge can be chosen
    digest: str


class RunChildrenBegin(BaseModel):
    workflow_id: str
    digest: str
    merge: bool = False  # Merge when all children are done
    # Whether an Agent may resolve the Conflicts of the Combine step, after which a Gate follows
    # (ADR-0038). It is no part of the digest, and the Project doesn't remember it.
    resolve_conflicts: bool = False


@router.get("/tasks/{task_id}/run-children", response_model=RunChildrenPlanRead)
def read_plan(
    task_id: int,
    session: SessionDep,
    github: GitHubDep,
    host: SessionHostDep,
    read_paths: ReadPathsDep,
):
    """The Child Tasks Run children would carry out, in order, with their text, the ones left out
    and why, and the Workflows to choose from.
    """
    parent, found = run_children.preview(session, github, host, read_paths, task_id)
    numbers = numbers_of(
        session,
        [
            task_id,
            *(c.task_id for c in found.children),
            *(b for c in found.children for b in c.blocked_by),
            *(o.task_id for o in found.left_out),
        ],
    )
    return RunChildrenPlanRead(
        task_id=task_id,
        task_number=numbers[task_id],
        task_title=parent.title,
        children=[
            PlannedChildRead(
                task_id=c.task_id,
                task_number=numbers[c.task_id],
                issue_number=c.text.number,
                title=c.title,
                body=c.text.body,
                comments=[ChildCommentRead(author=a, text=t) for a, t in c.text.comments],
                notes=[ChildNoteRead(author=a, text=t) for a, t in c.text.notes],
                labels=list(c.labels),
                blocked_by=list(c.blocked_by),
                blocked_by_numbers=[numbers[b] for b in c.blocked_by],
            )
            for c in found.children
        ],
        left_out=[
            LeftOutRead(
                task_id=o.task_id,
                task_number=numbers.get(o.task_id),
                title=o.title,
                reason=o.reason,
                message=o.message,
            )
            for o in found.left_out
        ],
        workflows=[
            OfferedWorkflowRead(id=w.id, name=w.name, description=w.description)
            for w in found.workflows
        ],
        refusal=(
            RefusalRead(reason=found.refusal[0], message=found.refusal[1])
            if found.refusal
            else None
        ),
        merge_unavailable=(
            MergeUnavailableRead(
                reason=found.merge_unavailable[0], message=found.merge_unavailable[1]
            )
            if found.merge_unavailable
            else None
        ),
        digest=found.digest,
    )


@router.post(
    "/tasks/{task_id}/run-children",
    response_model=RunRead,
    status_code=201,
    dependencies=[user_only("Run children")],
)
def begin_run_children(
    task_id: int,
    body: RunChildrenBegin,
    session: SessionDep,
    github: GitHubDep,
    host: SessionHostDep,
    read_paths: ReadPathsDep,
    runs: RunsDep,
):
    """Begin the Run that carries out the Child Tasks shown, on the Workflow chosen. It is
    refused with `plan_changed` if they are not what the digest was made from.
    """
    run_id = run_children.begin(
        runs,
        session,
        github,
        host,
        read_paths,
        task_id,
        body.workflow_id,
        body.digest,
        body.merge,
        body.resolve_conflicts,
    )
    return read_run(session, _get_run(session, run_id), runs)
