import logging
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager, nullcontext
from datetime import datetime
from functools import partial
from threading import Event, Thread

from anyio import to_thread
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from cdeck.access import AccessMiddleware
from cdeck.agents.registry import CLAUDE_CODE, CODEX, Agent, claude_code_agent, codex_agent
from cdeck.board import (
    backups as database_backups,
)
from cdeck.board import (
    continue_fresh,
    file_cleanup,
    handoff_pickup,
    merge_progress,
    merge_waiting,
    session_notifications,
    sync,
    watch,
    worktrees,
)
from cdeck.board import (
    sessions as board_sessions,
)
from cdeck.board.models import utcnow
from cdeck.changes import Changes, PublishRequestedChanges, closed_on_shutdown
from cdeck.config import Settings, get_settings
from cdeck.db import database_file, make_engine, run_checkpoints, run_migrations
from cdeck.errors import register_error_handlers
from cdeck.git import Git, GitCli
from cdeck.github import GhCli, GitHub
from cdeck.push_sender import PushSender, WebPushSender
from cdeck.routers import (
    agents,
    backends,
    backups,
    continue_fresh_offer,
    desk,
    dispatch_sheet,
    events,
    ideas,
    intake,
    models,
    project_drafts,
    project_runs,
    projects,
    pull_requests,
    renumbering,
    run_children,
    run_next,
    runs,
    sessions,
    skills,
    starting_points,
    step_memory,
    task_blockers,
    task_claims,
    task_files,
    task_labels,
    task_publishing,
    tasks,
    terminal,
    trigger_notes,
    web_push,
    workflow_check,
    workflow_drafts,
    workflow_files,
    workflows,
)
from cdeck.session_host import SessionHost, TmuxSessionHost
from cdeck.workflows import records
from cdeck.workflows.draft_notifications import DraftNotifier
from cdeck.workflows.notifications import RunNotifier
from cdeck.workflows.read_ahead import ReadAhead
from cdeck.workflows.read_paths import RUNTIME_PATHS, ReadPathPolicy
from cdeck.workflows.runs import Runs
from cdeck.workflows.take_ons import TakeOns

logger = logging.getLogger(__name__)
# How long a shutdown waits for a merge under way, well within the time systemd gives a stop.
MERGE_WAIT_SECONDS = 60

api = APIRouter(prefix="/api")

THREAD_STOP_TIMEOUT_SECONDS = 5
# How often the backups look whether the last is more than a day old.
BACKUP_LOOK_SECONDS = 600


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


api.include_router(projects.router)
api.include_router(project_drafts.router)
api.include_router(tasks.router)
api.include_router(intake.router)
api.include_router(ideas.router)
api.include_router(sessions.router)
api.include_router(continue_fresh_offer.router)
api.include_router(step_memory.router)
api.include_router(events.router)
api.include_router(skills.router)
api.include_router(terminal.uploads)
api.include_router(web_push.router)
api.include_router(workflows.router)
api.include_router(starting_points.router)
api.include_router(workflow_check.router)
api.include_router(workflow_drafts.router)
api.include_router(workflow_files.router)
api.include_router(runs.router)
api.include_router(run_children.router)
api.include_router(run_next.router)
api.include_router(pull_requests.router)
api.include_router(project_runs.router)
api.include_router(desk.router)
api.include_router(dispatch_sheet.router)
api.include_router(task_blockers.router)
api.include_router(task_claims.router)
api.include_router(task_files.router)
api.include_router(task_labels.router)
api.include_router(task_publishing.router)
api.include_router(trigger_notes.router)
api.include_router(agents.router)
api.include_router(models.router)
api.include_router(backends.router)
api.include_router(backups.router)
api.include_router(renumbering.router)


def mount_frontend(app: FastAPI, settings: Settings) -> None:
    """Serve the built SPA. Unknown non-API paths fall back to index.html for client routing."""
    dist = settings.frontend_dist
    index = dist / "index.html"
    if not index.is_file():
        return

    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        # A path the API has no GET endpoint for, not a page: the client must get a 404.
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404)
        file = (dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(dist.resolve()):
            return FileResponse(file)
        return FileResponse(index)


@contextmanager
def background_thread(name: str, run: Callable[[Event], object]) -> Iterator[None]:
    """Call `run` in a thread of its own while the context lasts, then set the event it was given,
    which tells it to return.
    """
    stop = Event()
    thread = Thread(
        target=run,
        args=(stop,),
        name=name,
        daemon=True,  # one still waiting on GitHub or tmux must not keep the process alive
    )
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=THREAD_STOP_TIMEOUT_SECONDS)


def sync_timer(app: FastAPI, settings: Settings) -> AbstractContextManager[None]:
    """Run the Sync timer, unless it is turned off, while the app runs."""
    if not settings.sync_timer_enabled:
        return nullcontext()
    background = sync.BackgroundSync(
        app.state.engine,
        app.state.github,
        app.state.session_host,
        app.state.git,
        app.state.changes.publish,
        app.state.runs.begin_triggered,
    )
    run = partial(sync.run_timer, background, settings.sync_interval_seconds)
    return background_thread("sync-timer", run)


def database_checkpoints(app: FastAPI) -> AbstractContextManager[None]:
    """Copy the database's WAL into it while the app runs, off the requests that commit."""
    return background_thread("database-checkpoints", partial(run_checkpoints, app.state.engine))


def daily_backups(app: FastAPI, settings: Settings) -> AbstractContextManager[None]:
    """Back up the database while the app runs, unless that is turned off or the database is not a
    file: at startup if the last backup is over a day old, and then as such a day passes.
    """
    file = database_file(app.state.engine)
    if not settings.backup_enabled or file is None:
        return nullcontext()
    run = partial(
        database_backups.run_backups,
        file,
        settings.backup_dir or database_backups.default_folder(file),
        app.state.backup_status,
        app.state.changes.publish,
        BACKUP_LOOK_SECONDS,
    )
    return background_thread("database-backups", run)


def session_watch(app: FastAPI, settings: Settings) -> AbstractContextManager[None]:
    """Watch the Session host, unless that is turned off, while the app runs, sending
    Notifications of the Sessions it finds waiting on you, removing the Worktrees of Done Tasks
    whose Sessions it finds ended, and following each Continue fresh under way.
    """
    if not settings.session_watch_enabled:
        return nullcontext()
    notifier = session_notifications.SessionNotifier(
        app.state.engine, app.state.push_sender, settings.notification_delay_seconds
    )
    run = partial(
        watch.run_watch,
        app.state.engine,
        app.state.session_host,
        app.state.changes.publish,
        notifier.look,
        partial(
            worktrees.remove_done_worktree_in_background,
            app.state.engine,
            app.state.session_host,
            app.state.git,
            app.state.changes.publish,
        ),
        app.state.continue_freshes.follow,
        settings.session_watch_interval_seconds,
    )
    return background_thread("session-watch", run)


def condensing_of(
    agents: Mapping[str, Agent], settings: Settings
) -> dict[str, handoff_pickup.Condensing]:
    """What condenses the exchanges of each Agent's Sessions, with that Agent's model setting:
    nothing, with the model call turned off.
    """
    if not settings.handoff_summary:
        return {}
    models = {CLAUDE_CODE: settings.handoff_model, CODEX: settings.codex_handoff_model}
    return {
        key: (agent.condenser, models[key])
        for key, agent in agents.items()
        if agent.condenser is not None and key in models
    }


def pickup_of_exchanges(app: FastAPI, settings: Settings) -> AbstractContextManager[None]:
    """Write Handoff notes from the exchanges of ended Sessions while the app runs. It looks for
    them as often as the watch looks at the Session host, but in a thread of its own, so as not to
    hold the watch up, and with the watch turned off too.
    """
    run = partial(
        handoff_pickup.run_pickup,
        app.state.engine,
        app.state.session_host,
        condensing_of(app.state.agents, settings),
        app.state.changes.publish,
        settings.session_watch_interval_seconds,
    )
    return background_thread("handoff-pickup", run)


def cleanup_of_uploads(app: FastAPI, settings: Settings) -> AbstractContextManager[None]:
    """Remove the uploaded files no longer wanted while the app runs, looking as often as the watch
    looks at the Session host, and with the watch turned off too.
    """
    run = partial(
        file_cleanup.run_cleanup,
        app.state.engine,
        app.state.session_host,
        settings.session_watch_interval_seconds,
    )
    return background_thread("file-cleanup", run)


def pending_triggers(app: FastAPI) -> AbstractContextManager[None]:
    """At start, begin the Runs of Labels you added that a restart came between and their Run."""
    return background_thread("pending-triggers", lambda stop: app.state.runs.begin_all_triggered())


def run_observer(app: FastAPI, settings: Settings) -> AbstractContextManager[None]:
    """Look at the Runs while the app runs, unless that is turned off, so that each is carried
    on when its Agent step has ended, as it was started apart from the app.
    """
    if not settings.run_observer_enabled:
        return nullcontext()

    def run(stop: Event) -> None:
        # Once, off the start: what a supervisor killed while cdeck was down left in /tmp.
        records.clean_up_after_all_supervisors()
        while not stop.wait(settings.run_observer_interval_seconds):
            app.state.runs.look()

    return background_thread("run-observer", run)


def create_app(
    settings: Settings | None = None,
    github: GitHub | None = None,
    session_host: SessionHost | None = None,
    push_sender: PushSender | None = None,
    git: Git | None = None,
    agents: Mapping[str, Agent] | None = None,
    runtime_paths: Sequence[str] = RUNTIME_PATHS,
    now: Callable[[], datetime] = utcnow,
    merge_pacing: merge_waiting.Pacing | None = None,
) -> FastAPI:
    """The app, wired to what it is given. `agents` are the Agents by key, Claude Code and Codex
    if none are given. Starting needs the launcher of the Agent it opens, and Claude Code's
    condenser and step adapter, and listing an Agent's skills its skill lister. `runtime_paths` are
    the runtime directories no Grant may read, which only a test whose files are under one of them
    has reason to change. `now` is the clock a Merge step asks the time of, which only a test moves.
    `merge_pacing` is the time a press of Merge goes by while it waits for checks, likewise.
    """
    settings = settings or get_settings()
    stopping = Event()  # set once the app is to stop

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        run_migrations(app.state.engine)
        app.state.changes = Changes()
        app.state.stopping.clear()
        with (
            closed_on_shutdown(app.state.changes, app.state.stopping),
            app.state.continue_freshes.running(),  # before the watch, so that it ends after it
            database_checkpoints(app),
            daily_backups(app, settings),
            sync_timer(app, settings),
            session_watch(app, settings),
            pickup_of_exchanges(app, settings),
            cleanup_of_uploads(app, settings),
            run_observer(app, settings),
            pending_triggers(app),
            app.state.take_ons.running(),  # last, so that it ends first
        ):
            yield
            # Before the wait for a merge: no Take on may save during it. The signal that stops the
            # server has set it already, but the app can be stopped without one.
            app.state.stopping.set()
            # A merge under way is let finish: the server stops waiting for its request after a
            # few seconds, and then ends the process once the app has shut down. One that waits for
            # checks has seen `stopping`, and ends without merging.
            merges = merge_progress.of(app.state.engine)
            if not await to_thread.run_sync(merges.wait_until_idle, MERGE_WAIT_SECONDS):
                logger.error("Stopping while a merge is still working")

    app = FastAPI(title="cdeck", lifespan=lifespan)
    app.state.stopping = stopping
    app.state.merge_pacing = merge_pacing or merge_waiting.RealPacing()
    app.state.wip_limit = settings.wip_limit
    app.state.backup_dir = settings.backup_dir
    app.state.backup_status = database_backups.BackupStatus()
    app.state.engine = make_engine(settings.database_url)
    app.state.github = github or GhCli()
    app.state.agents = (
        dict(agents)
        if agents is not None
        else {CLAUDE_CODE: claude_code_agent(settings), CODEX: codex_agent(settings)}
    )
    # Claude Code's launcher and step adapter are the app's defaults.
    agent = app.state.agents[CLAUDE_CODE]
    app.state.launcher = agent.require_launcher()
    app.state.session_host = session_host or TmuxSessionHost(
        app.state.launcher,
        launchers={key: a.launcher for key, a in app.state.agents.items() if a.launcher},
        cdeck_url=settings.local_url,
    )
    app.state.continue_freshes = continue_fresh.ContinueFreshes(
        app.state.engine,
        app.state.session_host,
        app.state.agents,
        lambda: app.state.changes.publish(),
        lambda task_id, note_id: board_sessions.prompt_of_start(
            app.state.engine, app.state.github, app.state.agents, task_id, note_id
        ),
        watched=settings.session_watch_enabled,
        stopping=stopping,
    )
    agent.require_condenser()  # Claude Code's, which the Agents are not to be without
    app.state.push_sender = push_sender or WebPushSender()
    app.state.git = git or GitCli()
    app.state.terminals = terminal.Terminals()
    app.state.step_adapter = agent.require_step_adapter()
    # What each Agent that can run a step keeps its login in, which no Grant may read.
    step_adapters = {k: a.step_adapter for k, a in app.state.agents.items() if a.step_adapter}
    app.state.read_paths = ReadPathPolicy(
        database_file=database_file(app.state.engine),
        agent_paths={
            path: allowed
            for adapter in step_adapters.values()
            for path, allowed in adapter.credential_paths.items()
        },
        runtime_paths=runtime_paths,
    )
    app.state.draft_notifier = DraftNotifier(app.state.engine, app.state.push_sender)
    app.state.runs = Runs(
        app.state.engine,
        app.state.step_adapter,
        app.state.git,
        lambda: app.state.changes.publish(),
        RunNotifier(app.state.engine, app.state.push_sender),
        github=app.state.github,
        session_host=app.state.session_host,
        now=now,
        agent_step_limit=settings.agent_step_limit,
        read_only_step_limit=settings.read_only_step_limit,
        agent_adapters=step_adapters,
        skill_listers={k: a.skill_lister for k, a in app.state.agents.items() if a.skill_lister},
        launchers={k: a.launcher for k, a in app.state.agents.items() if a.launcher},
        stopping=stopping,
        agent_step_ceiling=settings.agent_step_ceiling,
        plan_hold_percent=settings.plan_hold_percent,
        read_paths=app.state.read_paths,
        sync=lambda project_id: sync.sync_in_background(
            sync.BackgroundSync(
                app.state.engine,
                app.state.github,
                app.state.session_host,
                app.state.git,
                lambda: app.state.changes.publish(),
                lambda project_id: app.state.runs.begin_triggered(project_id),
            ),
            project_id,
        ),
    )
    app.state.take_ons = TakeOns(
        app.state.engine,
        app.state.runs,
        app.state.github,
        lambda: app.state.changes.publish(),
        stopping,
    )
    app.state.read_ahead = ReadAhead(app.state.engine, app.state.github, stopping)
    app.add_middleware(PublishRequestedChanges, publish=lambda: app.state.changes.publish())
    # Added last, so that it stands in front of everything.
    app.add_middleware(AccessMiddleware, allowed_hosts=settings.allowed_hosts.split(","))
    register_error_handlers(app)
    app.include_router(api)
    app.include_router(terminal.router)
    mount_frontend(app, settings)
    return app


app = create_app()
