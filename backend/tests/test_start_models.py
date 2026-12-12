"""Starting a Session with a chosen model, which the Task keeps for Resume."""

from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from test_conversation_tracking import SWITCHED, watched, watching  # noqa: F401 - fixture
from test_projects import make_project
from test_resume import resumed
from test_start import full_now, refused, start, started
from test_starter_skills import switch
from test_tasks import board, make_task

from cdeck.session_host import ResumedConversation


def set_default(client: TestClient, model: str | None) -> None:
    assert (
        client.put("/api/default-model", json={"agent": "claude-code", "model": model}).status_code
        == 204
    )


def launched_model(host: FakeSessionHost) -> str | None:
    return host.launches[-1].model


def resumed_model(client: TestClient, host: FakeSessionHost, task_id: int) -> str | None:
    """The model the Task's Resume runs with, found by ending its Session and Resuming it."""
    for live in live_ids(host):
        host.end(live)
    resumed(client, task_id)
    return launched_model(host)


def new_task(client: TestClient, tmp_path: Path) -> dict:
    return make_task(client, make_project(client, tmp_path)["id"])


@pytest.mark.parametrize("default", [None, "sonnet"])
def test_a_chosen_model_is_launched_and_resumed_with(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, default: str | None
) -> None:
    set_default(client, default)
    task = new_task(client, tmp_path)

    started(client, task["id"], model="opus")

    assert launched_model(session_host) == "opus"
    assert resumed_model(client, session_host, task["id"]) == "opus"


@pytest.mark.parametrize("chosen", [{}, {"model": None}], ids=["absent", "null"])
def test_default_runs_with_the_default_model_which_the_task_keeps(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, chosen: dict
) -> None:
    set_default(client, "sonnet")
    task = new_task(client, tmp_path)

    started(client, task["id"], **chosen)
    set_default(client, "haiku")  # a later change leaves the conversation's model

    assert launched_model(session_host) == "sonnet"
    assert resumed_model(client, session_host, task["id"]) == "sonnet"


def test_default_without_a_default_model_leaves_the_model_to_the_agent(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = new_task(client, tmp_path)

    started(client, task["id"])
    set_default(client, "haiku")  # the conversation was started without one

    assert launched_model(session_host) is None
    assert resumed_model(client, session_host, task["id"]) is None


@pytest.mark.parametrize(("fresh", "kept"), [({"model": "haiku"}, "haiku"), ({}, None)])
def test_start_fresh_replaces_the_tasks_model(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    fresh: dict,
    kept: str | None,
) -> None:
    task = new_task(client, tmp_path)
    started(client, task["id"], model="opus")
    session_host.end(task["id"])

    started(client, task["id"], **fresh)

    assert launched_model(session_host) == kept
    assert resumed_model(client, session_host, task["id"]) == kept


def test_a_failed_start_fresh_keeps_the_earlier_model(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = new_task(client, tmp_path)
    started(client, task["id"], model="opus")
    session_host.end(task["id"])
    session_host.launch_failure = "Claude Code exited."

    assert start(client, task["id"], model="haiku").status_code == 409
    session_host.launch_failure = None

    assert resumed_model(client, session_host, task["id"]) == "opus"


def test_the_model_of_a_conversation_prompted_during_a_failed_launch_stays_stored(
    watching: TestClient,  # noqa: F811 - the fixture
    session_host: FakeSessionHost,
    tmp_path: Path,
) -> None:
    task = new_task(watching, tmp_path)
    started(watching, task["id"], model="opus")
    session_host.end(task["id"])

    def prompt_the_new_conversation() -> None:
        session_host.report_conversation(task["id"], SWITCHED)
        watched(session_host)

    session_host.during_launch = prompt_the_new_conversation
    session_host.launch_failure = "Claude Code exited."
    assert start(watching, task["id"], model="haiku").status_code == 409  # Start fresh
    session_host.launch_failure = None

    assert resumed_model(watching, session_host, task["id"]) == "haiku"
    assert session_host.launches[-1].conversation == ResumedConversation(SWITCHED)


def test_resume_takes_no_model(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = new_task(client, tmp_path)
    started(client, task["id"], model="opus")
    session_host.end(task["id"])

    resumed(client, task["id"], model="haiku")  # not a field of a Resume

    assert launched_model(session_host) == "opus"


@pytest.mark.parametrize("model", ["gpt-9", ""])
def test_an_unknown_model_is_refused_and_launches_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, model: str
) -> None:
    pid, a, _, c = full_now(client, tmp_path)
    before = board(client, pid)

    response = start(client, c["id"], model=model, swap_out_task_id=a["id"])

    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "unknown_model"
    assert (session_host.launches, board(client, pid)) == ([], before)
    # No hold was left behind to stand in the way of the next Start.
    started(client, c["id"], model="opus", swap_out_task_id=a["id"])


def test_a_swap_after_a_full_now_keeps_the_model(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, a, _, c = full_now(client, tmp_path)
    refused(client, session_host, pid, c["id"], model="opus")

    started(client, c["id"], model="opus", swap_out_task_id=a["id"])

    assert launched_model(session_host) == "opus"


def test_stop_it_and_continue_keeps_each_sessions_model(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder = started(client, make_task(client, pid, "holder")["id"], model="opus")
    wanted = make_task(client, pid, "wanted")
    session_host.report_conversation(holder["id"], SWITCHED)
    refused(client, session_host, pid, wanted["id"], model="haiku")

    started(client, wanted["id"], model="haiku", stop_session_task_ids=[holder["id"]])

    assert launched_model(session_host) == "haiku"
    # The stopped Session's conversation is stored with the model it was launched with.
    assert resumed_model(client, session_host, holder["id"]) == "opus"
    assert session_host.launches[-1].conversation == ResumedConversation(SWITCHED)


def test_a_starter_skill_keeps_the_model(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    switch(client, project["id"], "tools:implement")
    task = make_task(client, project["id"])

    started(client, task["id"], starter_skill="tools:implement", model="opus")

    assert launched_model(session_host) == "opus"
    assert session_host.launches[-1].conversation.prompt.startswith("/tools:implement ")
