"""Read-only steps (Agent steps that don't change files, Model steps on Claude) run side by side
under a Read-only step limit of their own, apart from the Agent step limit of the steps that change
files (ADR-0035).
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from pydantic import ValidationError
from run_helpers import TRIAGE_LOCAL, dispatched, finished, get_run
from sqlmodel import Session, select
from test_creating_issue_steps import answer
from test_delegate_steps import children_commit, children_of, delegating, hang  # noqa: F401
from test_file_changing_steps import BUILD, LOOK, script, wait_until_called
from test_projects import make_project
from test_queue_order import held_by_a_session, state_of
from test_run_cancelling import wait_for_supervisor_to_end
from test_stopping_steps import cancel
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import switched_on

from cdeck.config import Settings
from cdeck.workflows import occupancy
from cdeck.workflows.models import StoppingAgent


@pytest.fixture
def parallel(client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path) -> dict:
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "build", BUILD, projects=project["name"])
    write_workflow(workflows, "look", LOOK, projects=project["name"])
    return project


def tasks(client: TestClient, project: dict, count: int) -> list[dict]:
    return [make_task(client, project["id"], f"task {n}") for n in range(count)]


def runs(client: TestClient) -> object:
    return client.app.state.runs


def queued_behind(client: TestClient, task: dict, workflow_id: str, *, agent: int, read: int):
    """A Run Dispatched while the limits had no room, which have room from now on."""
    runs(client)._agent_step_limit = 0
    runs(client)._read_only_step_limit = 0
    run = dispatched(client, task["id"], workflow_id)
    runs(client)._agent_step_limit = agent
    runs(client)._read_only_step_limit = read
    assert run["state"] == "queued"
    return run


# Settings


def test_the_read_only_step_limit_is_three_by_default_and_a_setting() -> None:
    assert Settings(_env_file=None).read_only_step_limit == 3
    assert Settings(_env_file=None, read_only_step_limit=5).read_only_step_limit == 5


@pytest.mark.parametrize("value", [0, -1])
def test_the_read_only_step_limit_is_at_least_one(value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, read_only_step_limit=value)


def test_the_agent_step_limit_stays_one_by_default() -> None:
    assert Settings(_env_file=None).agent_step_limit == 1


# Limits


def test_a_read_only_step_starts_while_a_file_changing_one_runs_at_the_defaults(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    gate = script(claude, tmp_path, held=True)
    one, two = tasks(client, parallel, 2)

    building = dispatched(client, one["id"], "build")
    looking = dispatched(client, two["id"], "look")

    assert (building["state"], looking["state"]) == ("running", "running")
    gate.touch()
    assert finished(client, building["id"])["state"] == "completed"
    assert finished(client, looking["id"])["state"] == "completed"


def test_the_fourth_read_only_step_waits_for_a_place_for_read_only_steps(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    gate = script(claude, tmp_path, held=True)
    found = [dispatched(client, t["id"], "look") for t in tasks(client, parallel, 4)]

    assert [r["state"] for r in found] == ["running"] * 3 + ["queued"]
    assert found[3]["queued_for"] == "read_only_cap"
    gate.touch()
    assert [finished(client, r["id"])["state"] for r in found] == ["completed"] * 4


def test_file_changing_steps_keep_waiting_for_the_agent_step_limit(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    script(claude, tmp_path, held=True)
    one, two = tasks(client, parallel, 2)

    dispatched(client, one["id"], "build")
    second = dispatched(client, two["id"], "build")

    assert (second["state"], second["queued_for"]) == ("queued", "cap")


def test_the_ceiling_holds_both_kinds_together(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    script(claude, tmp_path, held=True)
    runs(client)._agent_step_ceiling = 2
    one, two, three, four = tasks(client, parallel, 4)

    dispatched(client, one["id"], "build")
    dispatched(client, two["id"], "look")
    reading = dispatched(client, three["id"], "look")
    writing = dispatched(client, four["id"], "build")

    assert (reading["state"], reading["queued_for"]) == ("queued", "ceiling")
    assert (writing["state"], writing["queued_for"]) == ("queued", "cap")  # its own limit first


def test_the_ceiling_holds_a_file_changing_step_below_its_own_limit(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    script(claude, tmp_path, held=True)
    runs(client)._agent_step_ceiling = 2
    one, two, three = tasks(client, parallel, 3)

    dispatched(client, one["id"], "look")
    dispatched(client, two["id"], "look")
    writing = dispatched(client, three["id"], "build")

    assert (writing["state"], writing["queued_for"]) == ("queued", "ceiling")


# A stopping step


def stopping_workflow(workflows: Path, project: dict, *, changes_files: bool) -> None:
    text = TRIAGE_LOCAL if not changes_files else TRIAGE_LOCAL.replace("changes_files: false", "")
    write_workflow(workflows, "triage", text, projects=project["name"])


def test_a_stopping_read_only_step_counts_under_the_read_only_limit(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    stopping_workflow(workflows, parallel, changes_files=False)
    runs(client)._read_only_step_limit = 1
    gone, one, two = tasks(client, parallel, 3)
    stopping = cancel(client, claude, tmp_path, gone["id"])
    script(claude, tmp_path, held=True)

    reading = dispatched(client, one["id"], "look")
    writing = dispatched(client, two["id"], "build")

    assert (reading["state"], reading["queued_for"]) == ("queued", "read_only_cap")
    assert writing["state"] == "running"  # the Agent step limit has its place
    stopping.stop()


def test_a_stopping_file_changing_step_counts_under_the_agent_step_limit(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    stopping_workflow(workflows, parallel, changes_files=True)
    gone, one, two = tasks(client, parallel, 3)
    stopping = cancel(client, claude, tmp_path, gone["id"])
    script(claude, tmp_path, held=True)

    reading = dispatched(client, one["id"], "look")
    writing = dispatched(client, two["id"], "build")

    assert reading["state"] == "running"
    assert (writing["state"], writing["queued_for"]) == ("queued", "cap")
    stopping.stop()


def test_a_step_still_stopping_is_noted_with_whether_it_changed_files(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    stopping_workflow(workflows, parallel, changes_files=False)
    task = make_task(client, parallel["id"], "gone")
    stopping = cancel(client, claude, tmp_path, task["id"])

    with Session(client.app.state.engine) as db:
        [noted] = db.exec(select(StoppingAgent)).all()
        assert noted.changes_files is False
        assert occupancy.running_step_count(db, changing=False) == 1
        assert occupancy.running_step_count(db, changing=True) == 0
        assert occupancy.running_step_count(db) == 1
    stopping.stop()


# Fairness: an older Queued Run holds back a newer one only where they compete


def test_an_older_queued_file_changing_run_does_not_hold_back_a_newer_read_only_one(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    script(claude, tmp_path, held=True)
    older, newer = tasks(client, parallel, 2)
    waiting = queued_behind(client, older, "build", agent=1, read=3)

    looking = dispatched(client, newer["id"], "look")

    assert looking["state"] == "running"
    assert state_of(client, waiting) == ("queued", "cap")


def test_an_older_queued_read_only_run_does_not_hold_back_a_newer_file_changing_one(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    script(claude, tmp_path, held=True)
    older, newer = tasks(client, parallel, 2)
    waiting = queued_behind(client, older, "look", agent=1, read=3)

    building = dispatched(client, newer["id"], "build")

    assert building["state"] == "running"
    assert state_of(client, waiting) == ("queued", "read_only_cap")


def test_an_older_queued_read_only_run_holds_back_a_newer_one_of_the_same_limit(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    script(claude, tmp_path, held=True)
    older, newer = tasks(client, parallel, 2)
    waiting = queued_behind(client, older, "look", agent=1, read=1)

    looking = dispatched(client, newer["id"], "look")

    assert (looking["state"], looking["queued_for"]) == ("queued", "read_only_cap")
    assert state_of(client, waiting) == ("queued", "read_only_cap")


def test_the_ceiling_makes_the_two_kinds_compete_for_a_place(
    client: TestClient, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    script(claude, tmp_path, held=True)
    runs(client)._agent_step_ceiling = 1
    older, newer = tasks(client, parallel, 2)
    waiting = queued_behind(client, older, "build", agent=1, read=3)

    looking = dispatched(client, newer["id"], "look")

    assert (looking["state"], looking["queued_for"]) == ("queued", "read_only_cap")
    assert state_of(client, waiting) == ("queued", "cap")


# A Run going straight on


NOTE = "  - id: note\n    type: notify\n    message: Half way.\n"
LOOK_THEN_LOOK = (
    LOOK + "  - id: then\n    type: agent\n    changes_files: false\n    prompt: More.\n"
)
LOOK_NOTE_LOOK = (
    LOOK + NOTE + "  - id: then\n    type: agent\n    changes_files: false\n    prompt: More.\n"
)
BUILD_THEN_BUILD = BUILD + "  - id: then\n    type: agent\n    prompt: Again.\n"
BUILD_THEN_LOOK = (
    BUILD + "  - id: then\n    type: agent\n    changes_files: false\n    prompt: Look.\n"
)
BUILD_NOTE_LOOK = (
    BUILD + NOTE + "  - id: then\n    type: agent\n    changes_files: false\n    prompt: Look.\n"
)


def going_on(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    text: str,
) -> tuple[dict, dict]:
    """A Run of `text` whose first step finishes while an older Queued Run in another Project
    could take the one place under the ceiling. Returns the older and the newer, both ended.
    """
    (tmp_path / "other").mkdir()
    mine = switched_on(client, git, tmp_path)
    other = make_project(client, tmp_path / "other", "other")
    write_workflow(workflows, "look", LOOK, projects="other")
    write_workflow(workflows, "two", text, projects=mine["name"])
    runs(client)._agent_step_ceiling = 1
    blocked = make_task(client, other["id"])
    gate = script(claude, tmp_path, held=True)
    older = held_by_a_session(client, blocked)
    newer = dispatched(client, make_task(client, mine["id"])["id"], "two")
    assert newer["state"] == "running"
    wait_until_called(claude)
    session_host.end(blocked["id"])
    gate.touch()
    return finished(client, older["id"]), finished(client, newer["id"])


def first_attempt(run: dict, step: int) -> dict:
    return run["steps"][step]["attempts"][0]


@pytest.mark.parametrize(
    "text",
    [LOOK_THEN_LOOK, LOOK_NOTE_LOOK, BUILD_THEN_BUILD],
    ids=["reads", "notify between", "builds"],
)
def test_a_run_going_straight_on_to_a_step_of_the_same_limit_passes_an_older_queued_run(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    text: str,
) -> None:
    older, newer = going_on(client, git, session_host, tmp_path, workflows, claude, text)

    assert (older["state"], newer["state"]) == ("completed", "completed")
    assert (
        first_attempt(newer, len(newer["steps"]) - 1)["started_at"]
        < first_attempt(older, 0)["started_at"]
    )


@pytest.mark.parametrize(
    "text", [BUILD_THEN_LOOK, BUILD_NOTE_LOOK], ids=["direct", "notify between"]
)
def test_a_run_going_on_to_a_step_of_another_limit_queues_by_age(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    text: str,
) -> None:
    older, newer = going_on(client, git, session_host, tmp_path, workflows, claude, text)

    assert (older["state"], newer["state"]) == ("completed", "completed")
    assert (
        first_attempt(older, 0)["started_at"]
        < first_attempt(newer, len(newer["steps"]) - 1)["started_at"]
    )


# Child Runs


def test_independent_child_runs_run_side_by_side_at_an_agent_step_limit_of_two(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    runs(client)._agent_step_limit = 2
    _, run = delegating(client, github, tmp_path, workflows, claude, hang())
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    children = children_of(client, parent)

    assert [c["state"] for c in children] == ["running", "running", "queued"]
    assert [c["queued_for"] for c in children] == [None, None, "cap"]
    for child in children:
        client.post(f"/api/runs/{child['id']}/cancel")
    wait_for_supervisor_to_end(client)


# The Gate's text


@pytest.mark.usefixtures("children_commit")
@pytest.mark.parametrize(
    ("limit_", "ceiling", "said"),
    [
        (1, None, "one at a time"),
        (3, None, "up to 3 at a time"),
        (3, 2, "up to 2 at a time"),
        (3, 1, "one at a time"),
        (2, 5, "up to 2 at a time"),
    ],
)
def test_the_gate_says_how_many_child_runs_go_at_a_time(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    limit_: int,
    ceiling: int | None,
    said: str,
) -> None:
    runs(client)._agent_step_limit = limit_
    runs(client)._agent_step_ceiling = ceiling
    _, run = delegating(client, github, tmp_path, workflows, claude)

    effect = {e["answer"]: e["effect"] for e in run["gate"]["effects"]}["go"]

    assert effect == (
        f"Creates 3 Sub-issues and begins a Child Run of Child flow on each, {said}. "
        "None build on an earlier one."
    )
    assert get_run(client, run["id"])["gate"]["effects"][0]["effect"] == effect
