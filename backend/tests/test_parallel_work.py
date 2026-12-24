"""`{{ parallel_work }}`: the Project's other unfinished Tasks whose branches hold commits, and
the files each changes (ADR-0068). Real git, and a Project not laid out like cdeck's: a Kotlin
tree on a default branch called `trunk`.
"""

import shutil
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from git_repository import git as run_git
from helpers import moved
from run_helpers import dispatched, finished
from stand_in_ollama import StandInOllama
from test_child_tasks import set_parent
from test_projects import make_project
from test_repeat_steps import prompts, returns
from test_tasks import make_task
from workflow_helpers import listed, write_workflow
from worktree_helpers import run_once, updated

from cdeck.git import GitCli

pytestmark = pytest.mark.heavy

MODEL_STEP = """\
version: 1
projects: [mine]
steps:
  - id: label
    type: model
    prompt: |
      BEGIN
      {{ parallel_work }}
      END
    backend: local
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {type: string, enum: [ready_for_agent, needs_info]}
        comment: {type: string}
"""

AGENT_STEP = """\
version: 1
projects: [mine]
steps:
  - {id: plan, type: agent, changes_files: false, prompt: "BEGIN\\n{{ parallel_work }}\\nEND"}
"""


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture
def git(tmp_path: Path) -> GitCli:
    return GitCli(tmp_path / "data" / "worktrees")


def commit(checkout: Path, *names: str) -> None:
    """Commit a change to each of the files, making those that are not there."""
    for name in names:
        path = checkout / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as file:
            file.write(f"{name}\n")
    run_git(checkout, "add", "--", *names)
    run_git(checkout, "commit", "--quiet", "-m", "work")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    found = tmp_path / "app"
    found.mkdir()
    run_git(found, "init", "--quiet", "--initial-branch=trunk")
    commit(found, "app/src/Main.kt", "notes.txt")
    return found


@pytest.fixture
def project(client: TestClient, repository: Path) -> dict:
    found = make_project(client, repository, "mine")
    return updated(client, found["id"], parallel_sessions=True)


@pytest.fixture
def backend(client: TestClient, ollama: StandInOllama) -> None:
    fields = {"name": "local", "address": ollama.address, "model": "gemma4:e4b"}
    assert client.post("/api/backends", json=fields).status_code == 201


def with_branch(
    client: TestClient, host: FakeSessionHost, project: dict, title: str, *files: str
) -> tuple[dict, Path]:
    """A Task with a Worktree branch of its own, which has a commit of `files` if any are named."""
    task = make_task(client, project["id"], title)
    worktree = run_once(client, host, task["id"])
    moved(client, task["id"], "later")  # out of Now, which has a WIP limit
    if files:
        commit(worktree, *files)
    return client.get(f"/api/tasks/{task['id']}").json(), worktree


def told(client: TestClient, workflows: Path, ollama: StandInOllama, task: dict) -> str:
    """What a Model step of a Run of the Task is sent for `{{ parallel_work }}`."""
    write_workflow(workflows, "label", MODEL_STEP)
    ollama.answer({"outcome": "needs_info", "comment": "What version?"})
    run = finished(client, dispatched(client, task["id"], "label")["id"])
    assert run["state"] == "completed", run
    content = ollama.calls[-1]["messages"][0]["content"]
    return content.split("BEGIN\n", 1)[1].rsplit("\nEND", 1)[0]


def line(task: dict, files: str) -> str:
    return f"T-{task['number']} {task['title']}: {files}"


@pytest.mark.usefixtures("backend")
def test_the_other_unfinished_tasks_with_commits_are_listed_with_the_files_they_change(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    repository: Path,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
) -> None:
    first, _ = with_branch(client, session_host, project, "First", "notes.txt", "app/b.kt")
    with_branch(client, session_host, project, "Nothing committed")
    done, _ = with_branch(client, session_host, project, "Done", "done.txt")
    moved(client, done["id"], "done")
    make_task(client, project["id"], "No branch")
    second, second_tree = with_branch(client, session_host, project, "Second", "app/src/Main.kt")
    (second_tree / "uncommitted.txt").write_text("x")

    other_repository = tmp_path / "other"
    other_repository.mkdir()
    run_git(other_repository, "init", "--quiet", "--initial-branch=trunk")
    commit(other_repository, "x")
    other = make_project(client, other_repository, "other")
    other = updated(client, other["id"], parallel_sessions=True)
    with_branch(client, session_host, other, "Elsewhere", "elsewhere.txt")

    own, _ = with_branch(client, session_host, project, "Own", "own.txt")
    commit(repository, "after.txt")  # the default branch moves on after the branches parted

    assert told(client, workflows, ollama, own) == "\n".join(
        [line(first, "app/b.kt, notes.txt"), line(second, "app/src/Main.kt")]
    )


@pytest.mark.usefixtures("backend")
def test_a_task_with_no_others_is_told_there_is_none(
    client: TestClient, project: dict, workflows: Path, ollama: StandInOllama
) -> None:
    task = make_task(client, project["id"], "Alone")  # a Local Task with no branch

    assert told(client, workflows, ollama, task) == "(no parallel work)"


@pytest.mark.usefixtures("backend")
def test_branches_the_tasks_own_contains_are_left_out_and_sibling_child_tasks_are_listed(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    workflows: Path,
    ollama: StandInOllama,
) -> None:
    parent = make_task(client, project["id"], "Parent")
    blocker, blocker_tree = with_branch(client, session_host, project, "Blocker", "blocker.txt")
    sibling, _ = with_branch(client, session_host, project, "Sibling", "sibling.txt")
    own, own_tree = with_branch(client, session_host, project, "Own")
    for child in (blocker, sibling, own):
        assert set_parent(client, child["id"], parent["id"]).status_code == 200
    run_git(own_tree, "merge", "--quiet", "--ff-only", run_git(blocker_tree, "rev-parse", "HEAD"))

    assert told(client, workflows, ollama, own) == line(sibling, "sibling.txt")


@pytest.mark.usefixtures("backend")
def test_at_most_30_tasks_and_40_files_each_are_listed_and_the_rest_counted(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    workflows: Path,
    ollama: StandInOllama,
) -> None:
    many = [f"f{n:02}" for n in range(43)]
    first, _ = with_branch(client, session_host, project, "Many files", *many)
    others = [with_branch(client, session_host, project, f"t{n}", "a")[0] for n in range(31)]
    own = make_task(client, project["id"], "Own")

    lines = told(client, workflows, ollama, own).splitlines()

    assert lines[0] == line(first, f"{', '.join(many[:40])}, and 3 more")
    assert lines[1:30] == [line(task, "a") for task in others[:29]]
    assert lines[30:] == ["and 2 more"]


@pytest.mark.usefixtures("backend")
def test_a_branch_git_cant_read_has_its_files_unknown_and_a_gone_one_is_left_out(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    repository: Path,
    workflows: Path,
    ollama: StandInOllama,
) -> None:
    broken, broken_tree = with_branch(client, session_host, project, "Broken", "broken.txt")
    gone, gone_tree = with_branch(client, session_host, project, "Gone", "gone.txt")
    fine, _ = with_branch(client, session_host, project, "Fine", "fine.txt")
    tree = run_git(broken_tree, "rev-parse", "HEAD^{tree}")
    (repository / ".git" / "objects" / tree[:2] / tree[2:]).unlink()
    branch = run_git(gone_tree, "branch", "--show-current")
    shutil.rmtree(gone_tree)
    run_git(repository, "update-ref", "-d", f"refs/heads/{branch}")
    own = make_task(client, project["id"], "Own")

    assert told(client, workflows, ollama, own) == "\n".join(
        [line(broken, "(files unknown)"), line(fine, "fine.txt")]
    )


@pytest.mark.usefixtures("backend")
def test_where_git_fails_altogether_every_branch_is_unknown_and_the_step_goes_on(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    repository: Path,
    workflows: Path,
    ollama: StandInOllama,
) -> None:
    other, _ = with_branch(client, session_host, project, "Other", "a.txt")
    own = make_task(client, project["id"], "Own")
    shutil.rmtree(repository / ".git")

    assert told(client, workflows, ollama, own) == line(other, "(files unknown)")


@pytest.mark.usefixtures("backend")
def test_the_default_branch_is_that_of_origin_and_nothing_is_fetched(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    repository: Path,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
) -> None:
    origin = tmp_path / "origin.git"
    origin.mkdir()
    run_git(origin, "init", "--bare", "--quiet", "--initial-branch=trunk")
    run_git(repository, "remote", "add", "origin", str(origin))
    run_git(repository, "push", "--quiet", "origin", "trunk")
    run_git(repository, "fetch", "--quiet", "origin")
    run_git(repository, "remote", "set-head", "origin", "trunk")
    other, other_tree = with_branch(client, session_host, project, "Other", "a.txt")
    own = make_task(client, project["id"], "Own")
    # Merged on origin, which this repository has not heard of. Pushed from another one: since
    # git 2.56 a push to the path of `origin` updates what the repository knows of it.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    run_git(elsewhere, "init", "--quiet")
    run_git(elsewhere, "fetch", "--quiet", str(other_tree), "HEAD")
    run_git(elsewhere, "push", "--quiet", str(origin), "FETCH_HEAD:refs/heads/trunk")

    assert told(client, workflows, ollama, own) == line(other, "a.txt")


def test_an_agent_step_is_told_too(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    workflows: Path,
    claude: Path,
) -> None:
    other, _ = with_branch(client, session_host, project, "Other", "a.txt")
    own = make_task(client, project["id"], "Own")
    write_workflow(workflows, "plan", AGENT_STEP)
    returns(claude, {})

    run = finished(client, dispatched(client, own["id"], "plan")["id"])

    assert run["state"] == "completed", run
    assert "BEGIN\n" + line(other, "a.txt") + "\nEND" in prompts(claude)[-1]


def test_the_name_is_a_valid_reference(client: TestClient, project: dict, workflows: Path) -> None:
    write_workflow(workflows, "plan", AGENT_STEP)
    task = make_task(client, project["id"], "Own")

    [entry] = [e for e in listed(client, task["id"]) if e["id"] == "plan"]

    assert entry["usable"] is True, entry["unusable_reason"]
