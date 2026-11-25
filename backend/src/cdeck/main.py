from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from threading import Event, Thread

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from cdeck.access import AccessMiddleware
from cdeck.board import sync
from cdeck.config import Settings, get_settings
from cdeck.db import make_engine, run_migrations
from cdeck.errors import register_error_handlers
from cdeck.github import GhCli, GitHub
from cdeck.routers import claude_sessions, ideas, projects, tasks, terminal
from cdeck.session_host import SessionHost, TmuxSessionHost

api = APIRouter(prefix="/api")

TIMER_STOP_TIMEOUT_SECONDS = 5


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


api.include_router(projects.router)
api.include_router(tasks.router)
api.include_router(ideas.router)
api.include_router(claude_sessions.router)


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


@contextmanager
def sync_timer(app: FastAPI, settings: Settings) -> Iterator[None]:
    """Run the Sync timer, unless it is turned off, in a thread of its own while the app runs."""
    if not settings.sync_timer_enabled:
        yield
        return
    stop = Event()
    timer = Thread(
        target=sync.run_timer,
        args=(
            app.state.engine,
            app.state.github,
            app.state.session_host,
            settings.sync_interval_seconds,
            stop,
        ),
        name="sync-timer",
        daemon=True,  # a Sync still reading GitHub must not keep the process alive
    )
    timer.start()
    try:
        yield
    finally:
        stop.set()
        timer.join(timeout=TIMER_STOP_TIMEOUT_SECONDS)


def create_app(
    settings: Settings | None = None,
    github: GitHub | None = None,
    session_host: SessionHost | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        run_migrations(app.state.engine)
        with sync_timer(app, settings):
            yield

    app = FastAPI(title="cdeck", lifespan=lifespan)
    app.state.engine = make_engine(settings.database_url)
    app.state.github = github or GhCli()
    app.state.session_host = session_host or TmuxSessionHost(claude_args=settings.claude_args)
    app.add_middleware(AccessMiddleware, allowed_hosts=settings.allowed_hosts.split(","))
    register_error_handlers(app)
    app.include_router(api)
    app.include_router(terminal.router)
    mount_frontend(app, settings)
    return app


app = create_app()
