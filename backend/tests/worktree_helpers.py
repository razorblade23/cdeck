"""What the tests of Parallel Sessions and Worktrees share."""

from collections.abc import Callable
from pathlib import Path
from threading import enumerate as live_threads

from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from test_projects import make_project
from test_start import started
from test_start_concurrency import Meanwhile
from test_tasks import make_task

# The refusal of a change that needs the Project's turn while something else holds it.
BUSY_MESSAGE = (
    "A Session is being opened, a Worktree removed or the working directory changed in this "
    "Project, so nothing was done: try again once that is through."
)


def update(client: TestClient, project_id: int, **changes) -> Response:
    return client.patch(f"/api/projects/{project_id}", json=changes)


def updated(client: TestClient, project_id: int, **changes) -> dict:
    """Edit a Project, which must succeed."""
    response = update(client, project_id, **changes)
    assert response.status_code == 200, response.text
    return response.json()


def shown(client: TestClient, project_id: int) -> dict:
    """The Project as the API lists it."""
    [project] = [p for p in client.get("/api/projects").json() if p["id"] == project_id]
    return project


def switched_on(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on, in a repository of its own."""
    repository = tmp_path / "repository"
    git.make_repository(repository)
    project = make_project(client, repository)
    return updated(client, project["id"], parallel_sessions=True)


def directory(host: FakeSessionHost) -> Path:
    """The directory the latest Session was launched in."""
    return Path(host.launches[-1].working_dir)


def run_once(client: TestClient, host: FakeSessionHost, task_id: int) -> Path:
    """Start a Session and let it end, returning where it ran."""
    started(client, task_id)
    host.end(task_id)
    return directory(host)


def remove(client: TestClient, task_id: int, discard_unfinished: bool | None = None) -> Response:
    params = {} if discard_unfinished is None else {"discard_unfinished": discard_unfinished}
    return client.delete(f"/api/tasks/{task_id}/worktree", params=params)


def removed(client: TestClient, task_id: int, **options) -> dict:
    """Remove Worktree, which must succeed."""
    response = remove(client, task_id, **options)
    assert response.status_code == 200, response.text
    return response.json()


def with_worktree(
    client: TestClient, session_host: FakeSessionHost, project: dict, title: str = "task"
) -> tuple[dict, Path]:
    """A Task with a Worktree and no live Session."""
    task = make_task(client, project["id"], title)
    return task, run_once(client, session_host, task["id"])


def delete(client: TestClient, task_id: int, **params: bool) -> Response:
    return client.delete(f"/api/tasks/{task_id}", params=params)


def deleted(client: TestClient, task_id: int, **params: bool) -> None:
    """Delete the Task, which must succeed."""
    response = delete(client, task_id, **params)
    assert response.status_code == 204, response.text
    assert client.get(f"/api/tasks/{task_id}").status_code == 404


def while_adding(git: FakeGit, request: Callable, held_back: bool = False) -> Meanwhile:
    """Make the request while the next Worktree is being made."""
    meanwhile = Meanwhile(request, held_back)
    git.during_add = meanwhile
    return meanwhile


def shown_worktree(client: TestClient, task_id: int) -> tuple[str | None, bool]:
    """The Worktree directory the Task API shows, and its unfinished-work mark."""
    task = client.get(f"/api/tasks/{task_id}").json()
    return task["worktree_path"], task["worktree_unfinished"]


def removals_in_background() -> list:
    """The threads of the removals of Worktrees that no request waits for."""
    return [thread for thread in live_threads() if thread.name == "worktree-removal"]


def finish_removals() -> None:
    """Wait for every removal in the background to be over."""
    for thread in removals_in_background():
        thread.join(timeout=10)
    assert removals_in_background() == []


def break_it(worktree: Path) -> None:
    """Delete the Worktree's `.git` file, which leaves it broken."""
    (worktree / ".git").unlink()
