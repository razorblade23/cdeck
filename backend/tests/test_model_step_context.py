"""The local context a Model step may name: `{{ open_issues }}`, `{{ files }}`, `{{ commits }}`
and `{{ glossary }}` (ADR-0032), filled from the database and the working directory only.
"""

from pathlib import Path

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from git_repository import git
from intake_helpers import sync_and_take_on
from run_helpers import approved_text, dispatched, finished
from stand_in_ollama import StandInOllama
from test_projects import make_project
from test_sync import REPO
from test_tasks import board, make_task
from test_workflow_validation import HEAD
from workflow_helpers import listed, write_workflow

STEP = """\
version: 1
projects: [mine]
steps:
  - id: label
    type: model
    prompt: |
      BEGIN
      {{{{ {name} }}}}
      END
    backend: local
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {{type: string, enum: [ready_for_agent, needs_info]}}
        comment: {{type: string}}
"""


def run_step(
    client: TestClient, workflows: Path, ollama: StandInOllama, task: dict, name: str
) -> str:
    """What the local call is sent where a step names only `{{ <name> }}`, between its BEGIN and
    END lines, for a Run of the Task.
    """
    write_workflow(workflows, "label", STEP.format(name=name))
    ollama.answer({"outcome": "needs_info", "comment": "What version?"})
    approved = approved_text(task["title"]) if task.get("issue_number") else None
    run = finished(client, dispatched(client, task["id"], "label", approved)["id"])
    assert run["state"] == "completed", run
    content = ollama.calls[-1]["messages"][0]["content"]
    return content.split("BEGIN\n", 1)[1].rsplit("\nEND", 1)[0]


def local_task(client: TestClient, tmp_path: Path, ollama: StandInOllama) -> dict:
    fields = {"name": "local", "address": ollama.address, "model": "gemma4:e4b"}
    assert client.post("/api/backends", json=fields).status_code == 201
    project = make_project(client, tmp_path, "mine")
    return make_task(client, project["id"], "Fix the thing")


def repository(directory: Path) -> None:
    git(directory, "init", "--quiet", "--initial-branch=main")


def test_open_issues_lists_the_other_open_issues_by_number_with_their_labels(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    assert (
        client.post(
            "/api/backends",
            json={"name": "local", "address": ollama.address, "model": "gemma4:e4b"},
        ).status_code
        == 201
    )
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    github.open_issue(REPO, 12, "Second", labels=("bug", "ui"))
    github.open_issue(REPO, 3, "First")
    github.open_issue(REPO, 7, "Closed one")
    github.open_issue(REPO, 5, "Own")
    sync_and_take_on(client, project["id"])
    github.close_issue(REPO, 7)
    sync_and_take_on(client, project["id"])
    own = next(t for t in board(client, project["id"])["later"] if t["issue_number"] == 5)

    text = run_step(client, workflows, ollama, own, "open_issues")

    assert text == "#3 First\n#12 Second [bug, ui]"


def test_a_local_task_gets_open_issues_and_an_empty_project_says_so(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = local_task(client, tmp_path, ollama)

    assert run_step(client, workflows, ollama, task, "open_issues") == "(no other open Issues)"


def test_open_issues_are_capped_at_200_lines_and_the_rest_counted(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = local_task(client, tmp_path, ollama)
    project_id = task["project_id"]
    client.patch(f"/api/projects/{project_id}", json={"github_repo": REPO})
    for number in range(1, 206):
        github.open_issue(REPO, number, f"Issue {number}")
    sync_and_take_on(client, project_id)

    lines = run_step(client, workflows, ollama, task, "open_issues").splitlines()

    assert len(lines) == 201
    assert lines[0] == "#1 Issue 1" and lines[199] == "#200 Issue 200"
    assert lines[200] == "and 5 more"


def test_files_are_the_tracked_paths_capped_at_300_lines(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    repository(tmp_path)
    for n in range(305):
        (tmp_path / f"f{n:03}.txt").write_text("x")
    git(tmp_path, "add", "--all")
    task = local_task(client, tmp_path, ollama)

    lines = run_step(client, workflows, ollama, task, "files").splitlines()

    assert len(lines) == 301
    assert lines[0] == "f000.txt" and lines[299] == "f299.txt"
    tracked = len(git(tmp_path, "ls-files").splitlines())
    assert tracked >= 305 and lines[300] == f"and {tracked - 300} more"


def test_files_and_commits_say_why_where_git_fails_and_the_step_goes_on(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = local_task(client, tmp_path, ollama)  # tmp_path is no repository

    assert run_step(client, workflows, ollama, task, "files").startswith("(no files: ")
    assert run_step(client, workflows, ollama, task, "commits").startswith("(no commits: ")


def test_commits_are_the_last_20_as_short_hash_and_subject(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    repository(tmp_path)
    for n in range(22):
        git(tmp_path, "commit", "--quiet", "--allow-empty", "-m", f"change {n}")
    task = local_task(client, tmp_path, ollama)

    lines = run_step(client, workflows, ollama, task, "commits").splitlines()

    assert len(lines) == 20
    short, subject = lines[0].split(" ", 1)
    assert subject == "change 21" and short == git(tmp_path, "rev-parse", "--short", "HEAD")
    assert lines[-1].split(" ", 1)[1] == "change 2"


def test_the_glossary_is_cut_at_8000_characters_and_the_rest_counted(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    (tmp_path / "GLOSSARY.md").write_text("a" * 8000 + "b" * 123)
    task = local_task(client, tmp_path, ollama)

    text = run_step(client, workflows, ollama, task, "glossary")

    assert text == "a" * 8000 + "\n[… cut, 123 more characters]"


def test_a_short_glossary_is_given_whole_and_a_missing_one_is_said(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    task = local_task(client, tmp_path, ollama)
    assert run_step(client, workflows, ollama, task, "glossary") == "(no GLOSSARY.md)"

    (tmp_path / "GLOSSARY.md").write_text("# Words\n")
    assert run_step(client, workflows, ollama, task, "glossary").strip() == "# Words"


def test_the_context_names_are_valid_references_and_unknown_names_still_are_not(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    steps = "steps:\n  - {id: tell, type: notify, message: 'x {{ %s }}'}\n"
    task = make_task(client, make_project(client, tmp_path, "mine")["id"])
    for name in ("open_issues", "files", "commits", "glossary", "readme"):
        write_workflow(workflows, name, HEAD + steps % name)

    entries = {entry["id"]: entry for entry in listed(client, task["id"])}

    for name in ("open_issues", "files", "commits", "glossary"):
        assert entries[name]["usable"] is True, entries[name]["unusable_reason"]
    assert entries["readme"]["usable"] is False
    assert "`open_issues`, `files`, `commits`, `glossary`" in entries["readme"]["unusable_reason"]
