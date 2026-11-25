from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from cdeck.board.errors import DomainError


def register_error_handlers(app: FastAPI) -> None:
    """The one place domain errors become HTTP responses: 409, 422, 404 or 502 with a reason."""

    @app.exception_handler(DomainError)
    async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
        body = {"reason": exc.reason, "message": exc.message, **exc.data}
        return JSONResponse(status_code=exc.status_code, content=body)
