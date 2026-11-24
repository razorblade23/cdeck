from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from cdeck.config import Settings, get_settings
from cdeck.db import init_db

api = APIRouter(prefix="/api")


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def mount_frontend(app: FastAPI, settings: Settings) -> None:
    """Serve the built SPA. Unknown non-API paths fall back to index.html for client routing."""
    dist = settings.frontend_dist
    index = dist / "index.html"
    if not index.is_file():
        return

    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        file = (dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(dist.resolve()):
            return FileResponse(file)
        return FileResponse(index)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        init_db()
        yield

    app = FastAPI(title="cdeck", lifespan=lifespan)
    app.include_router(api)
    mount_frontend(app, settings)
    return app


app = create_app()
