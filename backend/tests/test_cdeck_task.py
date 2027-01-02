"""`cdeck task create`, `show` and `list`, run against the real app."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import open_and_sync
from test_projects import make_project
from test_sync import REPO
from test_tasks import make_task
from tmux_server import Tmux, new, project_dir
from worktree_helpers import with_worktree

from cdeck.cli import main
from cdeck.cli.address import cdeck_url
from cdeck.session_command import ensure_command_directory


@pytest.fixture
def elsewhere(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A directory that is in no Project, as the `project` fixture's is the test's own."""
    return tmp_path_factory.mktemp("elsewhere")


def task_of(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()


# create


def test_create_prints_the_number_of_the_new_task(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    cwd = project["working_dir"]

    result = cdeck_cli("create", "Fix the thing", "--body", "It breaks.", cwd=cwd)

    number = int(result.out.strip().removeprefix("T-"))
    assert (result.code, result.err) == (
        0,
        f"T-{number} is in Intake until the person takes it on in cdeck.\n",
    )
    task = task_of(client, number)
    assert (task["title"], task["body"], task["column"]) == (
        "Fix the thing",
        "It breaks.",
        "intake",
    )
    assert task["issue_number"] is None


def test_create_takes_the_body_from_standard_input(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    piped = "line one\n\nline two\n"

    result = cdeck_cli(
        "create", "From a pipe", "--body", "-", stdin=piped, cwd=project["working_dir"]
    )

    number = int(result.out.strip().removeprefix("T-"))
    assert task_of(client, number)["body"] == "line one\n\nline two\n"


def test_create_sets_labels_as_an_agents(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    result = cdeck_cli(
        "create", "t", "-l", "bug", "--label", "needs-triage", cwd=project["working_dir"]
    )

    task = task_of(client, int(result.out.strip().removeprefix("T-")))
    assert [(x["name"], x["origin"]) for x in task["labels"]] == [
        ("bug", "agent"),
        ("needs-triage", "agent"),
    ]


def test_create_can_print_json(cdeck_cli: CdeckCli, project: dict) -> None:
    result = cdeck_cli("create", "t", "--json", cwd=project["working_dir"])

    assert result.json()["title"] == "t"


def test_a_label_that_cannot_be_set_is_said_after_the_task_was_made(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    result = cdeck_cli("create", "t", "-l", "   ", cwd=project["working_dir"])

    assert result.code == 1
    assert "was created, but its Label" in result.err
    assert len(client.get(f"/api/projects/{project['id']}/board").json()["intake"]) == 1


def test_create_refuses_an_empty_title(cdeck_cli: CdeckCli, project: dict) -> None:
    result = cdeck_cli("create", "  ", cwd=project["working_dir"])

    assert result.code == 1
    assert "title is empty" in result.err


# show


def test_show_prints_what_an_agent_needs_of_a_local_task(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"], "Fix the thing", body="It breaks\non Tuesdays.")
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "bug"})

    result = cdeck_cli("show", f"T-{task['id']}", cwd=project["working_dir"])

    assert result.code == 0, result.err
    assert result.out == (
        f"T-{task['id']}: Fix the thing\n"
        "Issue: none (a Local Task)\n"
        "Column: later\n"
        "Labels: bug\n"
        "Assessment: none (untriaged)\n"
        "Priority: Normal, the default for an untriaged Task\n"
        "Parent: none\n"
        "Child Tasks: none\n"
        "Blocked by: none\n"
        "Blocks: none\n"
        "\n"
        "It breaks\non Tuesdays.\n"
        "\n"
        "Notes: none\n"
    )


def test_show_prints_the_assessment_and_the_track_the_projects_rules_give_it(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"], "Fix the thing")
    areas = [{"name": "ui", "description": "Pages."}, {"name": "auth", "description": "Sign-in."}]
    client.patch(f"/api/projects/{project['id']}", json={"areas": areas})
    body = {"kind": "technical", "effort": "small", "areas": ["ui", "auth"]}
    assert client.put(f"/api/tasks/{task['id']}/assessment", json=body).is_success

    shown = cdeck_cli("show", f"T-{task['id']}", cwd=project["working_dir"])
    as_json = cdeck_cli("show", f"T-{task['id']}", "--json", cwd=project["working_dir"])

    assert "Assessment: Kind technical, Effort small, Areas ui, auth\nTrack: default\n" in shown.out
    assert "Priority: Normal, from Track default\n" in shown.out
    found = json.loads(as_json.out)
    assert (found["kind"], found["effort"], found["areas"], found["track"]) == (
        "technical",
        "small",
        ["ui", "auth"],
        "default",
    )


def test_show_prints_a_priority_set_on_the_task_and_json_has_the_three_fields(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"], "Fix the thing")
    body = {"priority": "urgent"}
    assert client.put(f"/api/tasks/{task['id']}/priority", json=body).is_success

    shown = cdeck_cli("show", f"T-{task['id']}", cwd=project["working_dir"])
    found = cdeck_cli("show", f"T-{task['id']}", "--json", cwd=project["working_dir"]).json()

    assert "Priority: Urgent, set on this Task\n" in shown.out
    assert (found["priority"], found["priority_source"], found["own_priority"]) == (
        "urgent",
        "task",
        "urgent",
    )


def test_show_a_linked_task_by_its_issue_prints_the_issue_and_its_comments(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    github.comment(REPO, 7, "Looks real.\nSecond line.", author="octocat")
    github.comment(REPO, 7, "spam", hidden=True)

    result = cdeck_cli("show", "#7", cwd=project["working_dir"])

    assert result.code == 0, result.err
    lines = result.out.splitlines()
    assert lines[0] == f"T-{task['id']}: issue 7"
    assert lines[1].startswith("Issue: #7")
    assert "Comments (1), 1 hidden on GitHub:" in result.out
    assert "octocat" in result.out
    assert "  Looks real.\n  Second line." in result.out


def test_show_json_has_the_task_and_its_comments(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    github.comment(REPO, 7, "hello")

    shown = cdeck_cli("show", f"T-{task['id']}", "--json", cwd=project["working_dir"]).json()

    assert shown["number"] == task["number"]
    assert [c["text"] for c in shown["comments"]["comments"]] == ["hello"]


def test_a_task_by_number_is_read_in_the_project_named(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, elsewhere: Path
) -> None:
    task = make_task(client, project["id"], "anywhere")

    result = cdeck_cli("show", f"t-{task['number']}", "-p", "alpha", cwd=elsewhere)

    assert result.code == 0 and "anywhere" in result.out


def test_a_task_that_does_not_exist_is_an_error_with_a_code(
    cdeck_cli: CdeckCli, project: dict
) -> None:
    result = cdeck_cli("show", "T-999", cwd=project["working_dir"])

    assert result.code == 1
    assert result.out == ""
    assert "no Task 999" in result.err


def test_an_issue_without_a_task_says_what_to_do(cdeck_cli: CdeckCli, project: dict) -> None:
    result = cdeck_cli("show", "#99", cwd=project["working_dir"])

    assert result.code == 1
    assert "no Task for Issue #99" in result.err


@pytest.mark.parametrize("text", ["42", "T42", "#", "T-x"])
def test_a_reference_that_names_no_task_says_how_to_write_one(
    cdeck_cli: CdeckCli, project: dict, text: str
) -> None:
    result = cdeck_cli("show", text, cwd=project["working_dir"])

    assert result.code == 1
    assert "T-42" in result.err and "#42" in result.err


def test_a_task_of_another_project_is_not_shown_under_a_project_named(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, tmp_path: Path
) -> None:
    other = make_project(client, project_dir(tmp_path, "other"), "other")
    task = make_task(client, other["id"], "theirs")

    result = cdeck_cli("show", f"T-{task['id']}", "-p", "alpha")

    assert result.code == 1
    assert f"no Task {task['number']}" in result.err


# list


def test_list_has_the_open_tasks_and_filters_by_column_and_label(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    keep = make_task(client, project["id"], "keep", column="next")
    make_task(client, project["id"], "later one")
    done = make_task(client, project["id"], "finished", column="later")
    client.post(f"/api/tasks/{keep['id']}/labels", json={"name": "bug"})
    client.post(f"/api/tasks/{done['id']}/move", json={"column": "done", "position": 0})
    cwd = project["working_dir"]

    everything = cdeck_cli("list", cwd=cwd)
    in_next = cdeck_cli("list", "--column", "next", cwd=cwd)
    in_done = cdeck_cli("list", "-c", "done", cwd=cwd)
    labelled = cdeck_cli("list", "--label", "bug", cwd=cwd)
    nothing = cdeck_cli("list", "--label", "nope", cwd=cwd)

    assert [line.split("  ")[3] for line in everything.out.splitlines()] == ["keep", "later one"]
    assert in_next.out == f"T-{keep['id']}  next  -  keep  [bug]\n"
    assert in_done.out.startswith(f"T-{done['id']}  done")
    assert labelled.out == in_next.out
    assert nothing.out == "No Tasks.\n"


def test_list_json_is_the_tasks(cdeck_cli: CdeckCli, client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"], "one")

    result = cdeck_cli("list", "--json", cwd=project["working_dir"])

    assert [t["number"] for t in result.json()] == [task["number"]]


def test_list_shows_the_issue_of_a_linked_task(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_and_sync(client, github, project, 7)

    result = cdeck_cli("list", cwd=project["working_dir"])

    assert "  #7  issue 7" in result.out


# which Project


def test_the_project_is_found_from_a_subdirectory(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    sub = Path(project["working_dir"]) / "src" / "deep"
    sub.mkdir(parents=True)
    make_task(client, project["id"], "here")

    result = cdeck_cli("list", cwd=sub)

    assert "here" in result.out


def test_the_innermost_of_nested_projects_is_the_one(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    inner_dir = Path(project["working_dir"]) / "inner"
    inner_dir.mkdir()
    inner = make_project(client, inner_dir, "inner")
    make_task(client, inner["id"], "in inner")
    make_task(client, project["id"], "in outer")

    result = cdeck_cli("list", cwd=inner_dir)

    assert "in inner" in result.out and "in outer" not in result.out


@pytest.mark.parallel_sessions
def test_the_project_is_found_from_a_tasks_worktree(
    cdeck_cli: CdeckCli, client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project, "in a worktree")
    assert not str(worktree).startswith(project["working_dir"])
    (worktree / "sub").mkdir(exist_ok=True)

    result = cdeck_cli("list", "--column", "now", cwd=worktree / "sub")

    assert result.code == 0, result.err
    assert f"T-{task['id']}" in result.out


def test_a_project_can_be_named(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, elsewhere: Path
) -> None:
    make_task(client, project["id"], "named")

    result = cdeck_cli("list", "--project", "alpha", cwd=elsewhere)

    assert "named" in result.out


def test_outside_any_project_the_error_says_what_to_do(
    cdeck_cli: CdeckCli, project: dict, elsewhere: Path
) -> None:

    result = cdeck_cli("list", cwd=elsewhere)

    assert result.code == 1
    assert "--project" in result.err and "alpha" in result.err


def test_an_unknown_project_name_lists_the_known_ones(cdeck_cli: CdeckCli, project: dict) -> None:
    result = cdeck_cli("list", "-p", "nope")

    assert result.code == 1
    assert "no Project named 'nope'" in result.err and "alpha" in result.err


def test_an_archived_project_is_said_to_be_archived(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    client.post(f"/api/projects/{project['id']}/archive")

    result = cdeck_cli("list", "-p", "alpha")

    assert result.code == 1 and "archived" in result.err


# what is written is an Agent's


def test_an_agent_is_recorded_as_the_author_of_what_it_writes(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    result = cdeck_cli("create", "t", "-l", "x", cwd=project["working_dir"])

    task = task_of(client, int(result.out.strip().removeprefix("T-")))
    assert task["labels"][0]["origin"] == "agent"


# errors


def test_cdeck_not_running_is_an_error_on_stderr_with_a_code(tmp_path: Path) -> None:
    # The real transport, to a port nothing listens on.

    out, err = io.StringIO(), io.StringIO()

    code = main(
        ["task", "list"],
        env={"CDECK_URL": "http://127.0.0.1:1"},
        cwd=str(tmp_path),
        stdout=out,
        stderr=err,
    )

    assert code == 1
    assert out.getvalue() == ""
    assert "not answering at http://127.0.0.1:1" in err.getvalue()
    assert "Start it with `cdeck`" in err.getvalue()


def test_the_address_comes_from_the_port_setting_without_cdeck_url() -> None:
    assert cdeck_url({}) == "http://127.0.0.1:8420"
    assert cdeck_url({"CDECK_PORT": "9000"}) == "http://127.0.0.1:9000"
    assert cdeck_url({"CDECK_URL": "http://127.0.0.1:9001/"}) == "http://127.0.0.1:9001"


def test_a_command_line_that_is_not_understood_ends_with_code_2(cdeck_cli: CdeckCli) -> None:
    assert cdeck_cli("frobnicate").code == 2
    assert cdeck_cli("show").code == 2


# the command in a Session


def run_launcher(directory: str, *args: str, cwd: Path, **env: str) -> subprocess.CompletedProcess:
    # Without anything of the test's own environment, as a Session's PATH holds no virtualenv.
    clean = {"PATH": "/usr/bin:/bin", "HOME": str(cwd), **env}
    return subprocess.run(
        [os.path.join(directory, "cdeck"), *args],
        cwd=cwd,
        env=clean,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.heavy
def test_the_launcher_works_from_any_directory_with_another_virtualenv_active(
    tmp_path: Path,
) -> None:
    directory = ensure_command_directory(str(tmp_path / "data"))
    elsewhere = tmp_path / "elsewhere"
    # A directory that would shadow the `cdeck` package, were the working directory imported from.
    (elsewhere / "cdeck").mkdir(parents=True)
    (elsewhere / "cdeck" / "__init__.py").write_text("raise SystemExit('shadowed')")
    unrelated = tmp_path / "other-venv"
    (unrelated / "bin").mkdir(parents=True)

    result = run_launcher(
        directory,
        "task",
        "list",
        cwd=elsewhere,
        VIRTUAL_ENV=str(unrelated),
        PYTHONPATH=str(elsewhere),
        PATH=f"{unrelated / 'bin'}:/usr/bin:/bin",
        CDECK_URL="http://127.0.0.1:1",
    )

    assert result.returncode == 1, result.stderr
    assert "cdeck: cdeck is not answering at http://127.0.0.1:1" in result.stderr


def test_the_launcher_is_rewritten_when_it_is_wrong_and_holds_nothing_else(tmp_path: Path) -> None:
    directory = ensure_command_directory(str(tmp_path))
    launcher = Path(directory, "cdeck")
    launcher.write_text("stale")

    assert ensure_command_directory(str(tmp_path)) == directory

    assert sys.executable in launcher.read_text()
    assert os.access(launcher, os.X_OK)
    assert [p.name for p in Path(directory).iterdir()] == ["cdeck"]


@pytest.mark.heavy
def test_the_command_does_not_import_the_server() -> None:
    code = (
        "import sys; import cdeck.cli.app; "
        "bad = [m for m in ('fastapi', 'sqlmodel', 'sqlalchemy', 'cdeck.main', 'requests') "
        "if m in sys.modules]; print(bad)"
    )

    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=30
    )

    assert result.stdout.strip() == "[]", result.stderr


def test_a_session_has_the_command_first_on_its_path_and_cdecks_address(
    tmux: Tmux, tmp_path: Path
) -> None:
    tmux.host(cdeck_url="http://127.0.0.1:9123").launch(1, str(project_dir(tmp_path)), new())

    environment = tmux.environment()

    commands = tmux.config.parent / "bin"
    assert environment["PATH"].split(os.pathsep)[0] == str(commands)
    assert (commands / "cdeck").exists()
    assert environment["CDECK_URL"] == "http://127.0.0.1:9123"
    assert environment["CDECK_SESSION_TASK"] == "1"
    assert ".venv" not in environment["PATH"].split(os.pathsep)[0]
