from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session

from cdeck.board.errors import DomainError
from cdeck.board.task_numbers import has_task_ids, with_task_numbers


def register_error_handlers(app: FastAPI) -> None:
    """The one place domain errors become HTTP responses: 409, 422, 404 or 502 with a reason."""

    @app.exception_handler(DomainError)
    def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
        body = {"reason": exc.reason, "message": exc.message, **exc.data}
        if has_task_ids(body):  # each id goes with its number; the request's session is over
            with Session(request.app.state.engine) as db:
                body = with_task_numbers(db, body)
        return JSONResponse(status_code=exc.status_code, content=body)
