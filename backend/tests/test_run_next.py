"""Run Next: one confirmation Dispatches the Tasks of a Project's Next Column, in Card order, each
on the Workflow its own `▷ Run` would begin (ADR-0062).
"""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved, sync_later_by_number
from run_helpers import dispatched, finished, get_run
from sqlmodel import Session
from test_projects import make_project
from test_tasks import make_task
from test_track_handover import returns, triaging
from test_track_run import delete_file
from track_helpers import pick, set_track
from workflow_helpers import CHANGES_FILES, minimal, write_workflow

from cdeck.board.errors import RuleViolation
from cdeck.workflows.models import Run

AGENT = {"X-Cdeck-Author": "agent"}


@pytest.fixture
def project(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    found = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine", name="Triage flow")
    minimal(workflows, "sm", "mine", name="Small flow")
    assert pick(client, found["id"], triage="tri", small="sm").is_success
    return found


def queued(client: TestClient, project: dict, *titles: str) -> list[dict]:
    return [make_task(client, project["id"], t, column="next") for t in titles]


def plan_of(client: TestClient, project: dict) -> dict:
    response = client.get(f"/api/projects/{project['id']}/run-next")
    assert response.status_code == 200, response.text
    return response.json()


def begin(client: TestClient, project: dict, plan: dict, ids: list[int] | None = None, **kwargs):
    ids = [t["task_id"] for t in plan["tasks"]] if ids is None else ids
    return client.post(
        f"/api/projects/{project['id']}/run-next",
        json={"task_ids": ids, "digest": plan["digest"]},
        **kwargs,
    )


def runs_of(client: TestClient, task_id: int) -> list[dict]:
    return client.get(f"/api/tasks/{task_id}/runs").json()


def test_the_plan_lists_next_in_card_order_with_the_workflow_each_run_would_begin(
    client: TestClient, project: dict
) -> None:
    first, second, third = queued(client, project, "first", "second", "third")
    set_track(client, second["id"], "small")
    moved(client, third["id"], "next", position=0)

    plan = plan_of(client, project)

    assert [t["task_id"] for t in plan["tasks"]] == [third["id"], first["id"], second["id"]]
    assert [(t["workflow_id"], t["workflow_name"]) for t in plan["tasks"]] == [
        ("tri", "Triage flow"),
        ("tri", "Triage flow"),
        ("sm", "Small flow"),
    ]
    assert plan["tasks"][0]["rule_name"] is None and plan["tasks"][0]["rule_place"] is None
    assert plan["tasks"][2]["rule_name"] == "small"
    assert isinstance(plan["tasks"][2]["rule_place"], int)
    assert plan["tasks"][0]["waits"] is False
    assert plan["left_out"] == []


def test_a_task_with_an_unfinished_run_is_left_out(client: TestClient, project: dict) -> None:
    running, free = queued(client, project, "running", "free")
    dispatched(client, running["id"], "tri")

    plan = plan_of(client, project)

    assert [t["task_id"] for t in plan["tasks"]] == [free["id"]]
    [out] = plan["left_out"]
    assert (out["task_id"], out["reason"]) == (running["id"], "unfinished_run")
    assert out["title"] == "running" and out["message"]


def test_only_next_is_listed(client: TestClient, project: dict) -> None:
    [one] = queued(client, project, "one")
    make_task(client, project["id"], "later", column="later")
    other = make_task(client, project["id"], "now", column="now")

    plan = plan_of(client, project)

    assert [t["task_id"] for t in plan["tasks"]] == [one["id"]]
    assert other["id"] not in {t["task_id"] for t in plan["tasks"]}


def test_a_blocked_task_is_listed_and_says_it_will_wait(client: TestClient, project: dict) -> None:
    blocker, blocked = queued(client, project, "blocker", "blocked")
    response = client.post(
        f"/api/tasks/{blocked['id']}/blockers", json={"blocker_id": blocker["id"]}
    )
    assert response.status_code in (200, 201), response.text

    plan = plan_of(client, project)
    assert [t["waits"] for t in plan["tasks"]] == [False, True]

    result = begin(client, project, plan)
    assert result.status_code == 201, result.text
    [_, waiting] = result.json()["runs"]
    assert waiting["state"] == "queued" and waiting["steps"] == []


def test_confirming_begins_one_run_per_ticked_task_in_card_order(
    client: TestClient, project: dict
) -> None:
    first, second, third = queued(client, project, "first", "second", "third")
    set_track(client, third["id"], "small")
    plan = plan_of(client, project)

    response = begin(client, project, plan, [third["id"], first["id"]])

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["failed"] is None
    assert [r["task_id"] for r in body["runs"]] == [first["id"], third["id"]]
    assert [r["workflow_id"] for r in body["runs"]] == ["tri", "sm"]
    assert body["runs"][0]["id"] < body["runs"][1]["id"]
    assert runs_of(client, second["id"]) == []
    assert get_run(client, body["runs"][0]["id"])["state"] != "completed"
    left_out = plan_of(client, project)["left_out"]
    assert [o["task_id"] for o in left_out] == [first["id"], third["id"]]


def test_a_task_added_to_next_after_confirming_is_left_alone(
    client: TestClient, project: dict
) -> None:
    queued(client, project, "one")
    plan = plan_of(client, project)
    assert begin(client, project, plan).status_code == 201

    [added] = queued(client, project, "added")

    assert runs_of(client, added["id"]) == []


def test_a_task_not_in_the_plan_or_nothing_ticked_is_refused(
    client: TestClient, project: dict
) -> None:
    [one] = queued(client, project, "one")
    outsider = make_task(client, project["id"], "later", column="later")
    plan = plan_of(client, project)

    for ids in ([one["id"], outsider["id"]], []):
        response = begin(client, project, plan, ids)
        assert response.status_code == 422, response.text
        assert response.json()["reason"] == "invalid_input"
    assert runs_of(client, one["id"]) == []


def _changes(client: TestClient, project: dict, tasks: list[dict], workflows: Path) -> dict:
    return {
        "its text": lambda: client.patch(f"/api/tasks/{tasks[0]['id']}", json={"body": "Changed."}),
        "a note": lambda: client.post(
            f"/api/tasks/{tasks[0]['id']}/notes", json={"text": "A new note."}
        ),
        "a moved Card": lambda: moved(client, tasks[1]["id"], "next", position=0),
        "a new Task": lambda: make_task(client, project["id"], "new", column="next"),
        "the Workflow file": lambda: (
            minimal(workflows, "tri", "mine", name="Changed name")
            and (workflows / "tri.yaml").write_text(
                (workflows / "tri.yaml").read_text() + "  - {id: more, type: notify, message: hi}\n"
            )
        ),
        "a new reason to leave out": lambda: dispatched(client, tasks[1]["id"], "tri"),
    }


@pytest.mark.parametrize(
    "change",
    [
        "its text",
        "a note",
        "a moved Card",
        "a new Task",
        "the Workflow file",
        "a new reason to leave out",
    ],
)
def test_anything_that_changed_since_the_plan_was_shown_refuses_and_begins_nothing(
    client: TestClient, project: dict, workflows: Path, change: str
) -> None:
    tasks = queued(client, project, "one", "two")
    plan = plan_of(client, project)

    _changes(client, project, tasks, workflows)[change]()
    response = begin(client, project, plan)

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "plan_changed"
    assert runs_of(client, tasks[0]["id"]) == []  # the Run of the other Task is the change itself
    assert plan_of(client, project)["digest"] != plan["digest"]


def test_an_agent_may_not_run_next(client: TestClient, project: dict) -> None:
    [one] = queued(client, project, "one")
    plan = plan_of(client, project)

    response = begin(client, project, plan, headers=AGENT)

    assert response.status_code == 403, response.text
    assert runs_of(client, one["id"]) == []


def test_a_dispatch_that_fails_part_way_keeps_the_runs_begun_and_names_the_task(
    client: TestClient, project: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second, third = queued(client, project, "first", "second", "third")
    plan = plan_of(client, project)
    runs = client.app.state.runs
    real = runs.dispatch

    def failing(db, github, task_id, *args, **kwargs):
        if task_id == second["id"]:
            raise RuleViolation("workflow_unusable", "It can't run.")
        return real(db, github, task_id, *args, **kwargs)

    monkeypatch.setattr(runs, "dispatch", failing)

    response = begin(client, project, plan)

    assert response.status_code == 201, response.text
    body = response.json()
    assert [r["task_id"] for r in body["runs"]] == [first["id"]]
    assert body["failed"] == {
        "task_id": second["id"],
        "task_number": second["number"],
        "title": "second",
        "reason": "workflow_unusable",
        "message": "It can't run.",
    }
    assert len(runs_of(client, first["id"])) == 1
    assert runs_of(client, second["id"]) == [] and runs_of(client, third["id"]) == []


def test_a_run_begun_this_way_is_on_the_workflow_and_track_its_own_run_would_be_on(
    client: TestClient, project: dict
) -> None:
    """Dispatch is what Run Next does, so the Run records the Track as `▷ Run` would."""
    [task] = queued(client, project, "one")
    set_track(client, task["id"], "small")

    response = begin(client, project, plan_of(client, project))

    [run] = response.json()["runs"]
    assert run["workflow_id"] == "sm" and run["track"] == "small"


def left_out_of(client: TestClient, project: dict, task: dict) -> dict:
    [out] = [o for o in plan_of(client, project)["left_out"] if o["task_id"] == task["id"]]
    return out


def test_a_task_on_the_human_track_is_left_out_as_human_track(
    client: TestClient, project: dict
) -> None:
    [human, free] = queued(client, project, "human", "free")
    set_track(client, human["id"], "human")

    plan = plan_of(client, project)

    assert [t["task_id"] for t in plan["tasks"]] == [free["id"]]
    out = left_out_of(client, project, human)
    assert out["reason"] == "human_track" and "human Track" in out["message"]
    # `▷ Run` itself keeps its own code for it.
    refused = client.post(f"/api/tasks/{human['id']}/track-run", json={})
    assert refused.json()["reason"] == "track_human"
    assert refused.json()["message"] == out["message"]


def test_a_parent_task_is_left_out_with_a_pointer_to_run_children(
    client: TestClient, project: dict
) -> None:
    [parent] = queued(client, project, "parent")
    make_task(client, project["id"], "child", parent_id=parent["id"])

    plan = plan_of(client, project)

    assert plan["tasks"] == []
    out = left_out_of(client, project, parent)
    assert out["reason"] == "parent_task" and "Run children" in out["message"]


def test_a_task_whose_track_has_no_pick_is_left_out_in_the_cards_words(
    client: TestClient, project: dict, workflows: Path
) -> None:
    [task] = queued(client, project, "one")
    set_track(client, task["id"], "small")
    delete_file(client, "sm")  # the rule stays, with its Workflow emptied

    out = left_out_of(client, project, task)

    assert out["reason"] == "track_no_pick"
    assert (
        out["message"]
        == client.get(f"/api/projects/{project['id']}/track-picks").json()[0]["refusal_reason"]
    )


def test_a_task_whose_workflow_is_unusable_is_left_out_in_the_cards_words(
    client: TestClient, project: dict, workflows: Path
) -> None:
    [task] = queued(client, project, "one")
    set_track(client, task["id"], "small")
    (workflows / "sm.yaml").write_text("version: 1\nprojects: [mine]\nsteps: nonsense\n")

    out = left_out_of(client, project, task)

    assert out["reason"] == "track_pick_unusable"
    [card] = client.get(f"/api/projects/{project['id']}/track-picks").json()
    assert out["message"] == card["refusal_reason"]


def test_a_workflow_needing_parallel_sessions_is_left_out_where_they_are_off(
    client: TestClient, project: dict, workflows: Path
) -> None:
    [task] = queued(client, project, "one")
    set_track(client, task["id"], "small")
    write_workflow(workflows, "sm", CHANGES_FILES, projects="mine")

    out = left_out_of(client, project, task)

    assert out["reason"] == "track_pick_unusable" and "Parallel Sessions" in out["message"]


def test_a_task_that_becomes_left_out_or_runnable_changes_the_digest(
    client: TestClient, project: dict
) -> None:
    [task] = queued(client, project, "one")
    before = plan_of(client, project)["digest"]

    set_track(client, task["id"], "human")
    left = plan_of(client, project)["digest"]
    set_track(client, task["id"], "small")
    back = plan_of(client, project)["digest"]

    assert before != left and left != back


def test_a_blocked_task_is_begun_queued_with_no_step_reached(
    client: TestClient, project: dict
) -> None:
    blocker, blocked = queued(client, project, "blocker", "blocked")
    client.post(f"/api/tasks/{blocked['id']}/blockers", json={"blocker_id": blocker["id"]})

    result = begin(client, project, plan_of(client, project), [blocked["id"]])

    [run] = result.json()["runs"]
    assert (run["task_id"], run["state"], run["steps"]) == (blocked["id"], "queued", [])
    assert runs_of(client, blocker["id"]) == []


def test_a_triage_run_begun_by_run_next_passes_its_approval_on_once(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    moved(client, task["id"], "next")
    returns(claude, "small", "One file.")

    result = begin(client, project, plan_of(client, project))

    [started] = result.json()["runs"]
    ended = finished(client, started["id"])
    runs = sorted(runs_of(client, task["id"]), key=lambda r: r["id"])
    assert [r["workflow_id"] for r in runs] == ["triage", "small"]
    follow = get_run(client, runs[1]["id"])
    assert follow["carried_from"]["run_id"] == ended["id"]
    assert ended["follow_on"]["run_id"] == follow["id"]


def test_a_task_becoming_blocked_or_unblocked_since_the_plan_was_shown_is_refused(
    client: TestClient, project: dict
) -> None:
    blocker, blocked = queued(client, project, "blocker", "blocked")
    plan = plan_of(client, project)

    added = client.post(f"/api/tasks/{blocked['id']}/blockers", json={"blocker_id": blocker["id"]})
    assert added.status_code in (200, 201), added.text
    response = begin(client, project, plan)
    assert response.status_code == 409 and response.json()["reason"] == "plan_changed"

    plan = plan_of(client, project)
    removed = client.delete(f"/api/tasks/{blocked['id']}/blockers/{blocker['id']}")
    assert removed.status_code in (200, 204), removed.text
    response = begin(client, project, plan)
    assert response.status_code == 409 and response.json()["reason"] == "plan_changed"
    assert runs_of(client, blocked["id"]) == []


def test_a_linked_task_holds_its_issue_as_previewed_and_is_refused_if_it_was_edited(
    client: TestClient, tmp_path: Path, workflows: Path, github: FakeGitHub
) -> None:
    github.open_issue("org/team", 7, "linked piece", body="From the Issue.")
    found = make_project(client, tmp_path, "mine", github_repo="org/team")
    minimal(workflows, "tri", "mine", name="Triage flow")
    assert pick(client, found["id"], triage="tri").is_success
    linked = sync_later_by_number(client, found["id"])[7]
    moved(client, linked["id"], "next")
    plan = plan_of(client, found)
    assert [t["task_id"] for t in plan["tasks"]] == [linked["id"]]

    github.edit_issue(
        "org/team", 7, title="edited piece", body="Edited after the preview."
    )  # after

    response = begin(client, found, plan)
    assert response.status_code == 409 and response.json()["reason"] == "plan_changed"
    assert runs_of(client, linked["id"]) == []

    plan = plan_of(client, found)
    [run] = begin(client, found, plan).json()["runs"]
    github.edit_issue("org/team", 7, title="edited again", body="Edited once more.")
    with Session(client.app.state.engine) as db:
        held = db.get(Run, run["id"])
        assert held is not None
        assert (held.issue_title, held.issue_body) == ("edited piece", "Edited after the preview.")
