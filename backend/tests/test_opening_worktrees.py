"""`cdeck task` run in the new Worktree of a Session that is still opening."""

from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli, CliResult
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from test_new_session import new_session
from test_projects import make_project
from test_start import start
from test_start_concurrency import Meanwhile
from test_tasks import make_task
from worktree_helpers import directory, updated

pytestmark = pytest.mark.parallel_sessions


def listed_during_launch(host: FakeSessionHost, cdeck_cli: CdeckCli) -> list[CliResult]:
    """Have `cdeck task list` run, during the next launch, in the directory it is launched in."""
    results: list[CliResult] = []
    launch = host.launch

    def launch_and_list(task_id: int, working_dir: str, *args, **kwargs) -> None:
        during = Meanwhile(lambda: cdeck_cli("list", "--json", cwd=working_dir))

        def run() -> None:
            during()
            results.append(during.response())

        host.during_launch = run
        del host.launch  # only the next launch
        launch(task_id, working_dir, *args, **kwargs)

    host.launch = launch_and_list
    return results


def opening(client: TestClient, project_id: int, task_id: int, way: str) -> Response:
    """Open a Session by a Start of the Task, or by a New session in its Project."""
    return start(client, task_id) if way == "start" else new_session(client, project_id)


def openings(client: TestClient) -> list[dict]:
    response = client.get("/api/projects/opening-worktrees")
    assert response.status_code == 200, response.text
    return response.json()


def titles(result: CliResult) -> list[str]:
    assert result.code == 0, result.err
    return [task["title"] for task in result.json()]


@pytest.mark.parametrize("way", ["start", "new session"])
def test_the_command_finds_the_project_while_its_session_opens(
    client: TestClient,
    session_host: FakeSessionHost,
    cdeck_cli: CdeckCli,
    project: dict,
    way: str,
) -> None:
    task = make_task(client, project["id"], "mine")
    results = listed_during_launch(session_host, cdeck_cli)

    response = opening(client, project["id"], task["id"], way)

    assert response.is_success, response.text
    assert directory(session_host) != Path(project["working_dir"])
    [result] = results
    assert "mine" in titles(result)
    assert openings(client) == []
    assert "mine" in titles(cdeck_cli("list", "--json", cwd=directory(session_host)))


def test_two_projects_in_subfolders_of_one_repository_are_told_apart(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    cdeck_cli: CdeckCli,
    tmp_path: Path,
) -> None:
    repository = tmp_path / "monorepo"
    git.make_repository(repository)
    tasks = []
    for name in ("api", "web"):
        git.commit_folder(repository, f"services/{name}")
        folder = repository / "services" / name
        project = make_project(client, folder, name=name)
        updated(client, project["id"], parallel_sessions=True)
        tasks.append(make_task(client, project["id"], f"{name} task"))

    for name, task in zip(("api", "web"), tasks, strict=True):
        results = listed_during_launch(session_host, cdeck_cli)
        response = start(client, task["id"])
        assert response.is_success, response.text
        assert directory(session_host).parts[-2:] == ("services", name)
        assert titles(results[0]) == [f"{name} task"]


@pytest.mark.parametrize("way", ["start", "new session"])
def test_a_failed_opening_leaves_no_worktree_on_the_task_nor_held(
    client: TestClient, session_host: FakeSessionHost, project: dict, way: str
) -> None:
    task = make_task(client, project["id"], "mine")
    session_host.launch_failure = "Claude Code exited at once."
    held: list[list[dict]] = []
    session_host.during_launch = lambda: held.append(openings(client))

    response = opening(client, project["id"], task["id"], way)

    assert not response.is_success
    [[listed]] = held
    assert listed["project_id"] == project["id"]
    assert not Path(listed["path"]).exists()
    assert openings(client) == []
    [only] = client.get(f"/api/projects/{project['id']}/tasks").json()
    assert only["worktree_path"] is None
