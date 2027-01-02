"""A Priority you set on one Task, which wins over its Track's and its Parent Run's (ADR-0087).

The Project sorts its work by Kinds and Tracks of its own.
"""

from pathlib import Path

import stand_in_claude
import test_child_run_priority
from cdeck_cli_runner import CdeckCli
from fastapi.testclient import TestClient
from run_helpers import finished, get_run
from test_board_reads import queries_of
from test_child_run_priority import queued, run_children
from test_delegate_steps import children_commit  # noqa: F401  (an autouse fixture)
from test_queue_order import limit, queue_of, started_order, task_of_kind
from test_run_children import BUILT, family
from track_helpers import assess

AGENT = {"X-Cdeck-Author": "agent"}
project = test_child_run_priority.project


def set_priority(client: TestClient, task_id: int, level: str | None, **request):
    return client.put(f"/api/tasks/{task_id}/priority", json={"priority": level}, **request)


def read(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def priority_of(task: dict) -> tuple:
    return task["priority"], task["priority_source"], task["own_priority"]


def test_a_task_read_gives_the_priority_and_where_it_comes_from(client, project: dict) -> None:
    untriaged = task_of_kind(client, project["id"], None)
    task_id = task_of_kind(client, project["id"], "repair")
    assert priority_of(read(client, untriaged)) == ("normal", "default", None)
    assert priority_of(read(client, task_id)) == ("high", "track", None)
    assert read(client, task_id)["track"] == "bench"

    changed = set_priority(client, task_id, "low")

    assert changed.status_code == 200, changed.text
    assert priority_of(changed.json()) == ("low", "task", "low")
    assert priority_of(read(client, task_id)) == ("low", "task", "low")
    assert priority_of(set_priority(client, task_id, None).json()) == ("high", "track", None)
    assert priority_of(set_priority(client, untriaged, "urgent").json()) == (
        "urgent",
        "task",
        "urgent",
    )


def test_setting_it_changes_neither_the_assessment_nor_the_track(client, project: dict) -> None:
    task_id = task_of_kind(client, project["id"], "repair")
    before = read(client, task_id)

    after = set_priority(client, task_id, "urgent").json()

    kept = ("kind", "effort", "areas", "assessment_source", "assessment_reason", "track", "title")
    assert {k: after[k] for k in kept} == {k: before[k] for k in kept}


def test_an_unknown_level_is_refused_and_changes_nothing(client, project: dict) -> None:
    task_id = task_of_kind(client, project["id"], "repair")

    assert set_priority(client, task_id, "huge").status_code == 422
    assert client.put(f"/api/tasks/{task_id}/priority", json={}).status_code == 422
    assert priority_of(read(client, task_id)) == ("high", "track", None)


def test_an_agent_may_not_set_or_take_off_a_priority(client, project: dict) -> None:
    task_id = task_of_kind(client, project["id"], "repair")

    for level in ("urgent", None):
        response = set_priority(client, task_id, level, headers=AGENT)
        assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert priority_of(read(client, task_id)) == ("high", "track", None)


def test_a_queued_run_moves_at_once_and_still_runs_as_approved(
    client, project: dict, claude: Path
) -> None:
    stand_in_claude.script(claude, **BUILT)
    older = queued(client, task_of_kind(client, project["id"], "order"))
    task_id = task_of_kind(client, project["id"], "order")
    newer = queued(client, task_id)
    assert queue_of(client, project["id"]) == [older["id"], newer["id"]]

    assert set_priority(client, task_id, "urgent").status_code == 200

    assert queue_of(client, project["id"]) == [newer["id"], older["id"]]
    assert get_run(client, newer["id"])["state"] == "queued"
    limit(client, 1)
    assert started_order(client, [older, newer]) == [newer["id"], older["id"]]
    assert finished(client, newer["id"])["state"] == "completed"


def test_one_set_on_a_child_task_wins_over_its_parent_runs(
    client, cdeck_cli: CdeckCli, project: dict, claude: Path
) -> None:
    project_dir = project["working_dir"]
    stand_in_claude.script(claude, **BUILT)
    parent, (first, second) = family(client, project, None, None)
    assert assess(client, parent["id"], "recall").status_code == 200
    assert set_priority(client, parent["id"], "high").status_code == 200
    assert set_priority(client, second["id"], "low").status_code == 200
    normal = queued(client, task_of_kind(client, project["id"], "order"))

    runs = run_children(client, parent)

    by_task = {run["task_id"]: run for run in runs}
    raised, lowered = by_task[first["id"]], by_task[second["id"]]
    assert queue_of(client, project["id"]) == [raised["id"], normal["id"], lowered["id"]]
    # A Child Run's Task is read as its Run is ranked: the Parent Task's own Priority counts.
    child = read(client, first["id"])
    assert priority_of(child) == ("high", "parent", None)
    assert child["priority_parent_number"] == parent["number"]
    assert priority_of(read(client, second["id"])) == ("low", "task", "low")
    assert read(client, second["id"])["priority_parent_number"] is None
    shown = cdeck_cli("show", f"T-{child['number']}", cwd=project_dir)
    assert f"Priority: High, from the Parent Run of T-{parent['number']}\n" in shown.out, shown.err

    assert set_priority(client, second["id"], None).status_code == 200
    assert queue_of(client, project["id"]) == [raised["id"], lowered["id"], normal["id"]]
    limit(client, 1)
    started_order(client, [normal, raised, lowered])
    # With its Run finished the Child Task has its own Track's again.
    assert priority_of(read(client, first["id"]))[:2] == ("normal", "default")


def test_reading_the_board_takes_no_more_queries_for_more_child_runs(
    client, project: dict, claude: Path
) -> None:
    stand_in_claude.script(claude, **BUILT)
    path = f"/api/projects/{project['id']}/board?with_children=true"

    def a_family() -> None:
        parent, _ = family(client, project, None, None)
        assert assess(client, parent["id"], "recall").status_code == 200
        run_children(client, parent)

    a_family()
    one = queries_of(client, path)
    a_family()
    a_family()

    assert queries_of(client, path) == one
    cards = client.get(path).json()["later"]
    assert sum(card["priority_source"] == "parent" for card in cards) == 6
