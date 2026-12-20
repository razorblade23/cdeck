"""`cdeck task edit, label, note, move` and `finish`, and what the API refuses an Agent."""

import errno

import pytest
from cdeck_cli_runner import CdeckCli
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import open_and_sync
from test_tasks import make_task

import cdeck.cli.api as cli_api
from cdeck.cli import main
from cdeck.cli.api import Api, Reply, Unreachable


def fetch(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()


def names_of(client: TestClient, task_id: int) -> list[str]:
    return [label["name"] for label in fetch(client, task_id)["labels"]]


@pytest.fixture
def task(client: TestClient, project: dict) -> dict:
    return make_task(client, project["id"], "Fix", body="old")


# edit


def test_edit_changes_the_title_and_the_text_of_a_local_task(
    cdeck_cli: CdeckCli, client: TestClient, task: dict
) -> None:
    result = cdeck_cli("edit", f"T-{task['id']}", "--title", "New", "--body", "fresh")

    assert (result.code, result.out) == (0, f"T-{task['id']}\n")
    assert (fetch(client, task["id"])["title"], fetch(client, task["id"])["body"]) == (
        "New",
        "fresh",
    )


def test_edit_reads_the_text_from_standard_input(
    cdeck_cli: CdeckCli, client: TestClient, task: dict
) -> None:
    result = cdeck_cli("edit", f"T-{task['id']}", "--body", "-", stdin="a\n\nb\n")

    assert result.code == 0, result.err
    assert fetch(client, task["id"])["body"] == "a\n\nb\n"
    assert fetch(client, task["id"])["title"] == "Fix"


def test_edit_with_nothing_to_change_says_so(cdeck_cli: CdeckCli, task: dict) -> None:
    result = cdeck_cli("edit", f"T-{task['id']}")

    assert result.code == 1
    assert "Nothing to change" in result.err


def test_edit_of_a_linked_task_is_refused_with_the_reason(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [linked] = open_and_sync(client, github, project, 7)

    result = cdeck_cli("edit", f"T-{linked['id']}", "--title", "mine")

    assert result.code == 1
    assert "Issue #7 supplies this Task's title and body" in result.err
    assert fetch(client, linked["id"])["title"] == "issue 7"


# label


def test_label_adds_and_removes_labels_as_an_agents(
    cdeck_cli: CdeckCli, client: TestClient, task: dict
) -> None:
    assert cdeck_cli("label", f"T-{task['id']}", "bug", "ui").code == 0

    origins = {x["name"]: x["origin"] for x in fetch(client, task["id"])["labels"]}
    assert origins == {"bug": "agent", "ui": "agent"}

    result = cdeck_cli("label", f"T-{task['id']}", "--remove", "bug")

    assert (result.code, result.out) == (0, f"T-{task['id']}: ui\n")
    assert names_of(client, task["id"]) == ["ui"]


def test_label_keeps_one_triage_label(cdeck_cli: CdeckCli, client: TestClient, task: dict) -> None:
    cdeck_cli("label", f"T-{task['id']}", "needs-triage")

    cdeck_cli("label", f"T-{task['id']}", "ready-for-agent")

    assert names_of(client, task["id"]) == ["ready-for-agent"]


def test_label_without_a_name_says_so(cdeck_cli: CdeckCli, task: dict) -> None:
    result = cdeck_cli("label", f"T-{task['id']}")

    assert result.code == 1
    assert "No Label given" in result.err


def test_an_agents_label_fires_no_trigger_on_a_linked_task(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [linked] = open_and_sync(client, github, project, 7)

    cdeck_cli("label", f"T-{linked['id']}", "needs-triage")

    assert client.get(f"/api/tasks/{linked['id']}/runs").json() == []


# note


def test_note_adds_a_note_marked_as_an_agents_and_show_lists_it(
    cdeck_cli: CdeckCli, client: TestClient, task: dict
) -> None:
    assert cdeck_cli("note", f"T-{task['id']}", "Looks like a race.").code == 0

    shown = cdeck_cli("show", f"T-{task['id']}")

    assert "Notes (1):" in shown.out
    assert "an Agent," in shown.out
    assert "  Looks like a race." in shown.out
    as_json = cdeck_cli("show", f"T-{task['id']}", "--json").json()
    assert [(n["author"], n["text"]) for n in as_json["notes"]] == [("agent", "Looks like a race.")]


def test_note_reads_standard_input(cdeck_cli: CdeckCli, client: TestClient, task: dict) -> None:
    result = cdeck_cli("note", f"T-{task['id']}", stdin="line one\n\nline two\n")

    assert result.code == 0, result.err
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert note["text"] == "line one\n\nline two"


def test_an_empty_note_is_refused(cdeck_cli: CdeckCli, task: dict) -> None:
    result = cdeck_cli("note", f"T-{task['id']}", stdin="  \n")

    assert result.code == 1
    assert "empty" in result.err


# move


def test_move_goes_between_later_and_next_only(
    cdeck_cli: CdeckCli, client: TestClient, task: dict
) -> None:
    assert cdeck_cli("move", f"T-{task['id']}", "next").out == f"T-{task['id']}: next\n"
    assert fetch(client, task["id"])["column"] == "next"

    assert cdeck_cli("move", f"T-{task['id']}", "later").code == 0
    assert fetch(client, task["id"])["column"] == "later"

    for column in ("now", "done"):
        assert cdeck_cli("move", f"T-{task['id']}", column).code == 2
    assert fetch(client, task["id"])["column"] == "later"


# finish


def test_finish_moves_a_task_to_done(cdeck_cli: CdeckCli, client: TestClient, task: dict) -> None:
    result = cdeck_cli("finish", f"T-{task['id']}")

    assert (result.code, result.out) == (0, f"T-{task['id']}: done\n")
    assert fetch(client, task["id"])["column"] == "done"
    assert names_of(client, task["id"]) == []


def test_finish_as_wontfix_sets_the_label(
    cdeck_cli: CdeckCli, client: TestClient, task: dict
) -> None:
    cdeck_cli("label", f"T-{task['id']}", "ready-for-agent")

    result = cdeck_cli("finish", f"T-{task['id']}", "--wontfix")

    assert result.code == 0, result.err
    assert fetch(client, task["id"])["column"] == "done"
    assert names_of(client, task["id"]) == ["wontfix"]


def test_finish_is_refused_while_another_session_is_live_and_ends_nothing(
    cdeck_cli: CdeckCli, client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    session_host.open(task["id"])

    for env in (
        None,
        {"CDECK_URL": "http://127.0.0.1:8420", "CDECK_SESSION_TASK": str(task["id"] + 1)},
    ):
        result = cdeck_cli("finish", f"T-{task['id']}", env=env)
        assert result.code == 1
        assert "Another Session is live" in result.err

    assert fetch(client, task["id"])["column"] == "later"
    assert fetch(client, task["id"])["has_session"]


def test_finish_from_the_tasks_own_session_is_allowed_and_leaves_it_running(
    cdeck_cli: CdeckCli, client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    session_host.open(task["id"])
    env = {"CDECK_URL": "http://127.0.0.1:8420", "CDECK_SESSION_TASK": str(task["id"])}

    result = cdeck_cli("finish", f"T-{task['id']}", env=env)

    assert result.code == 0, result.err
    finished = fetch(client, task["id"])
    assert finished["column"] == "done"
    assert finished["has_session"]


# the API refuses what an Agent may not do


def test_the_command_shows_the_refusal_of_what_only_you_may_do(
    cdeck_cli: CdeckCli, client: TestClient, task: dict
) -> None:
    # `cdeck task` has no such subcommand, so the API's own message is what an Agent would meet.
    response = client.post(
        f"/api/tasks/{task['id']}/move",
        json={"column": "now", "position": 0},
        headers={"X-Cdeck-Author": "agent"},
    )

    assert response.status_code == 403
    assert response.json()["message"] == "An Agent may not move a Task into Now; only you can."


# the sandbox


class Blocked:
    def __init__(self, blocked: bool) -> None:
        self.blocked = blocked

    def send(self, method, url, *, json=None, params=None, headers) -> Reply:
        raise Unreachable("connection refused", blocked=self.blocked)


def test_a_sandbox_that_blocks_the_connection_is_named_with_the_rule_to_allow_it() -> None:
    api = Api("http://127.0.0.1:8420", Blocked(blocked=True))

    with pytest.raises(cli_api.CliError) as raised:
        api.get("/projects")

    message = raised.value.message
    assert "sandbox blocks" in message
    assert 'prefix_rule(pattern = ["cdeck", "task"], decision = "allow")' in message
    assert 'prefix_rule(pattern = ["cdeck", "run"], decision = "allow")' in message
    assert 'prefix_rule(pattern = ["cdeck", "workflow"], decision = "allow")' in message
    assert "Bash(cdeck task *)" in message and "Bash(cdeck run *)" in message
    assert "Bash(cdeck workflow *)" in message
    assert "not answering" not in message


def test_nobody_listening_is_still_told_to_start_cdeck() -> None:
    api = Api("http://127.0.0.1:8420", Blocked(blocked=False))

    with pytest.raises(cli_api.CliError) as raised:
        api.get("/projects")

    assert "not answering" in raised.value.message
    assert "sandbox" not in raised.value.message


@pytest.mark.parametrize("code", [errno.EPERM, errno.EACCES])
def test_the_real_transport_tells_a_refusal_by_the_system_from_nobody_listening(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    import requests

    def refuse(*args, **kwargs):
        try:
            raise OSError(code, "Operation not permitted")
        except OSError as cause:
            raise requests.ConnectionError("blocked") from cause

    monkeypatch.setattr(requests, "request", refuse)

    with pytest.raises(Unreachable) as raised:
        cli_api.RequestsTransport().send("GET", "http://127.0.0.1:1/api/x", headers={})

    assert raised.value.blocked


def test_a_refused_connection_to_a_closed_port_is_not_a_sandbox() -> None:
    with pytest.raises(Unreachable) as raised:
        cli_api.RequestsTransport().send("GET", "http://127.0.0.1:1/api/x", headers={})

    assert not raised.value.blocked
    assert main  # the command is importable as before


# Child Tasks have no Card outside Now, but an Agent still sees them


def test_list_shows_open_child_tasks_as_open_and_finish_takes_one_to_done(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    parent = make_task(client, project["id"], "spec", column="next")
    child = make_task(client, project["id"], "ticket", parent_id=parent["id"])
    cwd = project["working_dir"]

    listed = cdeck_cli("list", cwd=cwd)

    assert [line.split("  ")[:2] for line in listed.out.splitlines()] == [
        [f"T-{parent['id']}", "next"],
        [f"T-{child['id']}", "open"],
    ]
    assert cdeck_cli("finish", f"T-{child['id']}").code == 0
    assert fetch(client, child["id"])["column"] == "done"
    assert fetch(client, parent["id"])["child_progress"] == {"done": 1, "total": 1}


def test_an_agent_cannot_move_a_child_task_between_later_and_next(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    parent = make_task(client, project["id"], "spec", column="next")
    child = make_task(client, project["id"], "ticket", parent_id=parent["id"])

    for column in ("next", "later"):
        result = cdeck_cli("move", f"T-{child['id']}", column)
        assert result.code != 0
        assert "Parent Task's place decides" in result.err
    assert fetch(client, child["id"])["column"] == "later"
