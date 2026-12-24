"""Run Next on a Project (ADR-0062): what it would Dispatch, and Dispatching it."""

from fastapi import APIRouter
from pydantic import BaseModel

from cdeck.board.task_numbers import numbers_of
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import GitHubDep, ReadPathsDep, RunsDep, SessionDep
from cdeck.routers.run_children import LeftOutRead
from cdeck.routers.runs import RunRead, _get_run, read_run
from cdeck.workflows import run_next

router = APIRouter(tags=["run-next"])


class PlannedTaskRead(BaseModel):
    task_id: int
    task_number: int
    issue_number: int | None
    title: str
    workflow_id: str
    workflow_name: str
    rule_place: int | None  # the Track rule that matched; None for an untriaged Task
    rule_name: str | None
    waits: bool  # its Run waits in the Queue for its blockers


class RunNextPlanRead(BaseModel):
    """What Run Next would do now. `digest` is what beginning it must send back."""

    tasks: list[PlannedTaskRead]  # in Card order
    left_out: list[LeftOutRead]
    digest: str


class RunNextBegin(BaseModel):
    task_ids: list[int]  # the ticked ones, in any order
    digest: str


class FailureRead(LeftOutRead):
    """The Task whose Dispatch failed, with the reason's code and the words for it."""


class RunNextBegun(BaseModel):
    runs: list[RunRead]  # in Card order
    failed: FailureRead | None  # the Task whose Dispatch failed; those after it were not begun


@router.get("/projects/{project_id}/run-next", response_model=RunNextPlanRead)
def read_plan(project_id: int, session: SessionDep, github: GitHubDep, read_paths: ReadPathsDep):
    """The Tasks of the Project's Next Column that Run Next would Dispatch, in Card order, each
    with the Workflow its `▷ Run` would begin, and the ones left out and why.
    """
    _, plan = run_next.preview(session, github, read_paths, project_id)
    numbers = numbers_of(session, [t.task_id for t in (*plan.tasks, *plan.left_out)])
    return RunNextPlanRead(
        tasks=[
            PlannedTaskRead(
                task_id=t.task_id,
                task_number=numbers[t.task_id],
                issue_number=t.issue_number,
                title=t.title,
                workflow_id=t.workflow_id,
                workflow_name=t.workflow_name,
                rule_place=t.rule_place,
                rule_name=t.rule_name,
                waits=t.waits,
            )
            for t in plan.tasks
        ],
        left_out=[
            LeftOutRead(
                task_id=o.task_id,
                task_number=numbers[o.task_id],
                title=o.title,
                reason=o.reason,
                message=o.message,
            )
            for o in plan.left_out
        ],
        digest=plan.digest,
    )


@router.post(
    "/projects/{project_id}/run-next",
    response_model=RunNextBegun,
    status_code=201,
    dependencies=[user_only("Run Next")],
)
def begin_run_next(
    project_id: int,
    body: RunNextBegin,
    session: SessionDep,
    github: GitHubDep,
    read_paths: ReadPathsDep,
    runs: RunsDep,
):
    """Dispatch the ticked Tasks shown, one after another in Card order. It is refused with
    `plan_changed` if they are not what the digest was made from. If a Dispatch fails, the Runs
    already begun stay and `failed` names the Task.
    """
    begun = run_next.begin(
        runs, session, github, read_paths, project_id, body.task_ids, body.digest
    )
    return RunNextBegun(
        runs=[read_run(session, _get_run(session, i), runs) for i in begun.run_ids],
        failed=(
            FailureRead(
                task_id=begun.failed.task_id,
                task_number=numbers_of(session, [begun.failed.task_id]).get(begun.failed.task_id),
                title=begun.failed.title,
                reason=begun.failed.reason,
                message=begun.failed.message,
            )
            if begun.failed
            else None
        ),
    )
