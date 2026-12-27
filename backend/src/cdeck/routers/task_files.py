"""Attaching files to a Task, which needs no live Session."""

from typing import Annotated

from fastapi import APIRouter, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from cdeck.board import uploaded_files
from cdeck.routers.agent_rules import user_only
from cdeck.routers.file_body import FILE_BODY, read_file

router = APIRouter(tags=["tasks"])


@router.post(
    "/tasks/{task_id}/files",
    status_code=204,
    dependencies=[user_only("attach a file to a Task")],
    openapi_extra=FILE_BODY,
)
async def attach_file(
    request: Request,
    task_id: int,
    name: Annotated[str, Query()] = "",
    note_id: int | None = None,
) -> None:
    """Keep the file that is the request's body for the Task, and name its path at the end of the
    Task's body, or with `note_id` at the end of that Note of the Task's. `name` is the uploaded
    file's.
    """
    try:
        content = await read_file(request)
    except ClientDisconnect:
        return  # nobody is left to answer, and a file cut short is not kept
    state = request.app.state
    await run_in_threadpool(
        uploaded_files.attach_to_task,
        state.engine,
        state.session_host,
        task_id,
        name,
        content,
        note_id,
    )
