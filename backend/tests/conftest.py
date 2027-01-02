import os

# Keep tests off the real database file. Must run before cdeck.main is imported.
os.environ.setdefault("CDECK_DATABASE_URL", "sqlite://")
# No test syncs on a timer unless it says so in its own settings.
os.environ["CDECK_SYNC_TIMER_ENABLED"] = "false"
# Nor watches the Session host, whose listings a test may be counting on for itself.
os.environ["CDECK_SESSION_WATCH_ENABLED"] = "false"
# Nor looks at Runs, which a test that has one asks for itself when it is ready.
os.environ["CDECK_RUN_OBSERVER_ENABLED"] = "false"
# Nor backs up the database, which a test that wants a backup asks for in its own settings.
os.environ["CDECK_BACKUP_ENABLED"] = "false"
# Handoff notes are condensed as by default unless a test says otherwise, whatever the user's
# `.env` says. Only the fake condenser and stand-ins for `claude` are ever asked to.
os.environ["CDECK_HANDOFF_SUMMARY"] = "true"
os.environ["CDECK_HANDOFF_MODEL"] = "haiku"
# TestClient names itself "testserver" as the Host of its requests.
os.environ["CDECK_ALLOWED_HOSTS"] = "testserver"
# Every test passes the app a fake Session host. Should one forget, it still can't reach a
# tmux server of the user's.
os.environ.pop("TMUX", None)
os.environ["TMUX_TMPDIR"] = os.devnull  # no directory, so tmux can make no socket in it
# Nor the user's data directory, where the real Session host keeps the exchanges Sessions save.
os.environ["XDG_DATA_HOME"] = os.devnull
# Nor the user's Workflow files. A test that needs some asks for the `workflows` fixture.
os.environ["XDG_CONFIG_HOME"] = os.devnull

import shutil
import tempfile
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import stand_in_claude
import stand_in_codex
from cdeck_cli_runner import CdeckCli
from fake_condenser import FakeCondenser
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fake_skill_lister import FakeSkillLister
from fastapi.testclient import TestClient
from hook_events import Session
from merge_pacing import SkippingPacing
from migrated_database import fill_migrated
from process_cleanup import end_processes, processes_of_this_one
from run_helpers import GOOD_OUTPUT
from sqlalchemy import event
from stand_in_ollama import StandInOllama
from test_projects import make_project
from test_sync import REPO, make_synced_project
from tmux_server import STAND_IN, Tmux, project_dir
from worktree_helpers import switched_on, updated

from cdeck.agents import supervisor
from cdeck.agents.registry import CLAUDE_CODE, CODEX, claude_code_agent, codex_agent
from cdeck.board.models import Project, Task
from cdeck.config import Settings
from cdeck.main import create_app

pytest_plugins = ["heavy_tests"]


@pytest.fixture(autouse=True)
def no_scope_for_this_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that runs the supervisor in its own process must not move pytest into a systemd
    scope, whose other processes the supervisor would end. One started as a program, as cdeck
    starts it, is not affected.
    """
    load = supervisor._load_step_scope

    def without_scopes():
        module = load()
        module.enter = lambda name, limit: (None, False)
        module.problem = lambda: "Not in the test's own process."
        return module

    monkeypatch.setattr(supervisor, "_load_step_scope", without_scopes)


@pytest.fixture(autouse=True)
def ended_processes(request: pytest.FixtureRequest) -> Iterator[None]:
    """Ends the supervisors and Agents a test started, however it ended. Being autouse, it is torn
    down after the app and whatever else might still start one.
    """
    # Asked for before the test runs, as it can no longer be at teardown.
    has_directory = "tmp_path" in request.fixturenames
    tmp_path = request.getfixturevalue("tmp_path") if has_directory else None
    yield
    end_processes(tmp_path)


@pytest.fixture
def child_processes() -> Callable[[], list[str]]:
    """Lists the processes started since the test began that are still there, exited ones included.
    Not those from before it: a tmux client that an earlier test ended may be reaped only later.
    """
    before = set(processes_of_this_one())
    return lambda: [stat for pid, stat in processes_of_this_one().items() if pid not in before]


@pytest.fixture
def web_project(client: TestClient, tmp_path: Path) -> None:
    """The Project `web`, which the Workflow files of a test may name."""
    make_project(client, tmp_path, "web")


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def no_ci_is_found_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """For a test of a Merge step that has no checks to wait for: a commit with none is not
    waited 60 seconds for. A module asks for it with `usefixtures`. test_merge_waiting.py has the
    real limit.
    """
    monkeypatch.setattr("cdeck.workflows.merge_step.deciding.NO_CHECK_AFTER", timedelta(0))


@pytest.fixture
def agent_commits(git: FakeGit) -> None:
    """The fake git makes a commit when an Agent step adds its work, as a real Agent does."""
    git.commits_on_add = True


@pytest.fixture
def git(tmp_path: Path) -> FakeGit:
    return FakeGit(tmp_path / "data" / "worktrees")


@pytest.fixture
def session_host() -> FakeSessionHost:
    return FakeSessionHost()


@pytest.fixture
def condenser() -> FakeCondenser:
    return FakeCondenser()


@pytest.fixture
def skill_lister() -> FakeSkillLister:
    return FakeSkillLister()


@pytest.fixture
def push_sender() -> FakePushSender:
    return FakePushSender()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "parallel_sessions(repo=False): the `project` fixture is a Project with Parallel "
        "Sessions on, in a repository of its own, and with `repo`, the repo Sync reads",
    )


@pytest.fixture
def database_file() -> Iterator[Path]:
    """Where the database of `client` goes: a directory of its own, removed after the test."""
    with tempfile.TemporaryDirectory(prefix="cdeck-test-database-") as directory:
        yield Path(directory) / "cdeck.db"


@pytest.fixture
def app_clock() -> Callable[[], datetime] | None:
    """The clock the app's Runs asks the time of: the real one, until a module gives another."""
    return None


@pytest.fixture
def wip_limit() -> int | None:
    """The app's WIP limit: the default one, until a module or test gives another."""
    return None


@pytest.fixture
def merge_pacing() -> SkippingPacing:
    """The time a press of Merge waits by: no pause is slept, and each moves its clock on."""
    return SkippingPacing()


@pytest.fixture
def client(
    tmp_path: Path,
    app_clock: Callable[[], datetime] | None,
    wip_limit: int | None,
    merge_pacing: SkippingPacing,
    database_file: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    condenser: FakeCondenser,
    skill_lister: FakeSkillLister,
    push_sender: FakePushSender,
    git: FakeGit,
) -> Iterator[TestClient]:
    """The real app over HTTP, on a fresh, migrated database. It is in a file, as cdeck's is:
    in memory, all threads share one connection, and with it each other's transactions, so that what
    a request wrote could be gone by the time it was read back. The file is not in `tmp_path`, which
    a test may make a repository of.

    The frontend is pointed at an empty directory so a local `frontend/dist` build never adds
    a catch-all route that shadows routes the tests register.
    """
    settings = Settings(
        database_url=f"sqlite:///{database_file}",
        frontend_dist=tmp_path / "no-dist",
        **({} if wip_limit is None else {"wip_limit": wip_limit}),
    )
    # The fake git knows where a branch was pushed; some modules give a real one, which does not.
    github.pushed_head = lambda branch: getattr(git, "pushed_heads", {}).get(branch)
    app = create_app(
        settings,
        # The homes tests make are under pytest's temporary directory, which is under /tmp, so a
        # Grant's `~/...` path would be refused for that alone.
        runtime_paths=("/run",),
        github=github,
        session_host=session_host,
        agents={
            CLAUDE_CODE: claude_code_agent(
                settings, installed=True, condenser=condenser, skill_lister=skill_lister
            ),
            # Not installed, so Start offers none but Claude Code; its step adapter runs steps.
            CODEX: codex_agent(settings, installed=False),
        },
        push_sender=push_sender,
        git=git,
        **({} if app_clock is None else {"now": app_clock}),
        merge_pacing=merge_pacing,
    )
    fill_migrated(app.state.engine)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def cdeck_cli(client: TestClient, tmp_path: Path) -> CdeckCli:
    """Runs `cdeck task ...` against the app of `client`, returning its exit code and what it
    printed. The arguments come after `task`; `cwd`, `stdin` and `env` may be given.
    """
    return CdeckCli(client, tmp_path)


@pytest.fixture
def project(
    request: pytest.FixtureRequest, client: TestClient, git: FakeGit, tmp_path: Path
) -> dict:
    """A Project with a repo, not yet holding any Issue; with the `parallel_sessions` marker, one
    as that says.
    """
    parallel = request.node.get_closest_marker("parallel_sessions")
    if parallel is None:
        return make_synced_project(client, tmp_path)
    project = switched_on(client, git, tmp_path)
    if parallel.kwargs.get("repo", False):
        project = updated(client, project["id"], github_repo=REPO)
    return project


@pytest.fixture
def tmux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Tmux]:
    # A short directory of its own for the socket: a socket path has a low length limit.
    sockets = tempfile.mkdtemp(prefix="cdeck-tmux-")
    # A launch the teardown cuts short leaves its file here rather than in the temp directory.
    launches = tmp_path / "launches"
    launches.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(launches))
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.setenv("TMUX_TMPDIR", sockets)
    # Never the user's own settings, which a Session's status line command reads.
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.write_text(STAND_IN)
    claude.chmod(0o755)
    config = tmp_path / "tmux.conf"
    config.write_text("")
    server = Tmux(f"cdeck-test-{uuid.uuid4().hex[:12]}", claude, config)
    try:
        yield server
    finally:
        server.let_claude_exit()
        server.run("kill-server")
        shutil.rmtree(sockets, ignore_errors=True)


@pytest.fixture
def session(tmux: Tmux, tmp_path: Path) -> Session:
    return Session(tmux, project_dir(tmp_path))


@pytest.fixture
def workflows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The directory of Workflow files, which is empty and not the user's own."""
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    directory = config / "cdeck" / "workflows"
    directory.mkdir(parents=True)
    return directory


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in `claude` first on PATH, with a home and a data directory of the test's own, so
    that an Agent step can run. Its directory is returned: `stand_in_claude.script` says what it
    does, and `stand_in_claude.calls` how it was called.
    """
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    directory = stand_in_claude.install(tmp_path / "stand-in-bin")
    monkeypatch.setenv("PATH", stand_in_claude.in_path(directory))
    return directory


@pytest.fixture
def codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in `codex` first on PATH, with a home and a data directory of the test's own, so
    that a Codex Agent step can run. Its directory is returned: `stand_in_codex.script` says what
    it does, and `stand_in_codex.calls` how it was called.
    """
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    directory = stand_in_codex.install(tmp_path / "stand-in-bin")
    monkeypatch.setenv("PATH", stand_in_codex.in_path(directory))
    return directory


@pytest.fixture
def ollama(claude: Path) -> Iterator[StandInOllama]:
    """A stand-in Ollama, with the stand-in `claude` on PATH too, so that a test can see that
    nothing ran on Claude.
    """
    server = StandInOllama()
    server.start()
    server.answer(GOOD_OUTPUT)
    # A local Attempt that fails is followed by one on Claude (ADR-0028), which here fails too, so
    # that these tests end with the local Attempt's failure: test_local_fallback.py is for it.
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result({"outcome": "?"})]
    )
    yield server
    server.stop()


@pytest.fixture
def tracks_may_merge() -> Iterator[None]:
    """For the tests of merging, which are about something else than Tracks (ADR-0088): a new Task
    has an Assessment and a new Project's catch-all Track may merge without you, so that the
    Project's switch is what is left to turn on.
    """

    def assess(mapper: object, connection: object, task: Task) -> None:
        if task.kind is None:
            task.kind, task.effort = "technical", "small"

    def tick(mapper: object, connection: object, project: Project) -> None:
        catch_all = {**project.tracks[-1], "workflow": "", "merge_without_you": True}
        project.tracks = [*project.tracks[:-1], catch_all]

    event.listen(Task, "before_insert", assess)
    event.listen(Project, "before_insert", tick)
    yield
    event.remove(Task, "before_insert", assess)
    event.remove(Project, "before_insert", tick)
