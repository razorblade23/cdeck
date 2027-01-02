"""Run children can Merge when all children are done (ADR-0042): the plan says whether that can be
chosen, the choice is looked at again when confirmed, and one confirmation carries the whole chain
to the default branch. Through the HTTP API with the fake GitHub and the fake git.
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatched, get_run, wait_for_calls
from sqlmodel import Session, select
from test_blockers import block
from test_combine_steps import ended, step_of
from test_delegate_steps import CHILD, children_commit, children_of, hang  # noqa: F401
from test_projects import make_project
from test_run_cancelling import wait_for_supervisor_to_end
from test_run_children import (
    AGENT,
    BUILT,
    begin,
    family,
    label,
    plan_of,
    reasons_of,
    unlabel,
)
from test_sync import REPO, sync
from test_tasks import make_task
from test_unmerged_blockers import GATE, looked
from track_helpers import assess, lanes
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.workflows.models import Run

pytestmark = [
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

MERGE = "  - {id: merge, type: merge}\n"


@pytest.fixture
def project(client: TestClient, tmp_path: Path, workflows: Path, github: FakeGitHub) -> dict:
    """A Project with a GitHub repo that lets Runs merge without you."""
    github.add_repo(REPO)
    found = make_project(client, tmp_path, "mine", github_repo=REPO)
    write_workflow(workflows, "child", CHILD)
    return updated(client, found["id"], parallel_sessions=True, merge_without_you=True)


def task_of(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def merging(client: TestClient, parent: dict, **kwargs):
    plan = plan_of(client, parent["id"])
    body = {"workflow_id": "child", "digest": plan["digest"], "merge": True}
    return client.post(f"/api/tasks/{parent['id']}/run-children", json=body, **kwargs)


# --- What the plan says --------------------------------------------------------------------


def test_the_plan_says_merge_can_be_chosen_when_nothing_stands_in_the_way(
    client: TestClient, project: dict
) -> None:
    parent, _ = family(client, project, None)

    assert plan_of(client, parent["id"])["merge_unavailable"] is None


def test_the_plan_says_why_merge_cannot_be_chosen_when_the_switch_is_off(
    client: TestClient, project: dict
) -> None:
    updated(client, project["id"], merge_without_you=False)
    parent, _ = family(client, project, None)

    plan = plan_of(client, parent["id"])

    assert plan["merge_unavailable"]["reason"] == "switch_off"
    assert "Let Runs merge without you" in plan["merge_unavailable"]["message"]
    assert plan["refusal"] is None  # no refusal: the Run can begin without Merge


def test_the_plan_says_why_merge_cannot_be_chosen_when_the_project_has_no_repo(
    client: TestClient, project: dict
) -> None:
    updated(client, project["id"], github_repo=None)
    parent, _ = family(client, project, None)

    plan = plan_of(client, parent["id"])

    assert plan["merge_unavailable"]["reason"] == "no_repo"
    assert "a Run can't merge without one" in plan["merge_unavailable"]["message"]
    assert plan["refusal"] is None


def test_the_plan_names_a_child_task_left_out_for_another_reason_than_done(
    client: TestClient, project: dict
) -> None:
    parent, [ready, plain] = family(client, project, None, None)
    unlabel(client, plain["id"])

    plan = plan_of(client, parent["id"])

    assert reasons_of(plan) == {plain["id"]: "not_ready"}
    unavailable = plan["merge_unavailable"]
    assert unavailable["reason"] == "child_left_out"
    assert f"T-{plain['id']} piece 1" in unavailable["message"]
    assert plan["refusal"] is None


def test_child_tasks_in_done_are_not_left_out_for_merging(
    client: TestClient, project: dict
) -> None:
    parent, [_, done] = family(client, project, None, None)
    moved(client, done["id"], "done")

    plan = plan_of(client, parent["id"])

    assert reasons_of(plan) == {done["id"]: "in_done"}  # still listed, as before
    assert plan["merge_unavailable"] is None


# --- What confirming does ------------------------------------------------------------------


def test_the_definition_has_a_merge_step_between_combine_and_notify_only_if_chosen(
    client: TestClient, project: dict, claude: Path
) -> None:
    stand_in_claude.script(claude, sequence=[hang(), hang()])
    parent, _ = family(client, project, None)
    plan = plan_of(client, parent["id"])

    run = begin(client, parent["id"], plan).json()
    assert [o["type"] for o in run["outline"]] == ["delegate", "join", "combine", "notify"]
    client.post(f"/api/runs/{run['id']}/cancel")
    ended(client, run["id"])

    run = merging(client, parent).json()
    assert [o["type"] for o in run["outline"]] == [
        "delegate",
        "join",
        "combine",
        "merge",
        "notify",
    ]
    client.post(f"/api/runs/{run['id']}/cancel")
    ended(client, run["id"])


@pytest.mark.parametrize("change", ["switch_off", "no_repo"])
def test_merge_is_refused_when_it_cannot_be_chosen(
    client: TestClient, project: dict, change: str
) -> None:
    parent, _ = family(client, project, None)
    updated(
        client,
        project["id"],
        **{"github_repo": None} if change == "no_repo" else {"merge_without_you": False},
    )

    response = merging(client, parent)

    assert response.status_code == 409
    assert response.json()["reason"] == "merge_unavailable"
    assert client.get(f"/api/tasks/{parent['id']}/runs").json() == []


def test_the_switch_turned_off_after_the_plan_was_shown_refuses_the_choice(
    client: TestClient, project: dict
) -> None:
    parent, _ = family(client, project, None)
    plan = plan_of(client, parent["id"])
    assert plan["merge_unavailable"] is None
    updated(client, project["id"], merge_without_you=False)

    body = {"workflow_id": "child", "digest": plan["digest"], "merge": True}
    response = client.post(f"/api/tasks/{parent['id']}/run-children", json=body)

    assert response.status_code == 409
    assert response.json()["reason"] == "merge_unavailable"
    assert client.get(f"/api/tasks/{parent['id']}/runs").json() == []


def test_an_agent_cannot_choose_to_merge(client: TestClient, project: dict) -> None:
    parent, _ = family(client, project, None)

    response = merging(client, parent, headers=AGENT)

    assert response.status_code == 403
    assert response.json()["reason"] == "agent_forbidden"


# --- The chain -----------------------------------------------------------------------------


def test_one_confirmation_carries_the_children_through_to_the_merge(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    workflows: Path,
    claude: Path,
) -> None:
    write_workflow(workflows, "go", GATE.format(project="mine"))
    parent, kids = family(client, project, None, 0, None)
    waiting = make_task(client, project["id"], "next up")
    assert block(client, waiting["id"], parent["id"]).status_code == 200
    waiting_run = dispatched(client, waiting["id"], "go")
    assert looked(client, waiting_run["id"])["state"] == "queued"
    stand_in_claude.script(claude, sequence=[BUILT, BUILT, BUILT])

    response = merging(client, parent)

    assert response.status_code == 201, response.text
    done = ended(client, response.json()["id"])
    assert done["state"] == "completed", done
    combine, merge = step_of(done, "combine"), step_of(done, "merge")
    assert [c["task_id"] for c in combine["output"]["combined"]] == [k["id"] for k in kids]
    assert merge["state"] == "succeeded"
    assert merge["output"]["head"] == combine["output"]["tip"]
    assert [w[0] for w in github.writes] == ["create_ready_pull_request", "merge"]
    # The Parent Task and its combined Child Tasks are in Done, by one merge.
    after = [task_of(client, t) for t in [*kids, parent]]
    assert [t["column"] for t in after] == ["done"] * 4
    assert len({t["merged_pull_request_url"] for t in after}) == 1
    assert after[0]["merged_pull_request_url"] is not None
    # A Run waiting on the Parent Task has begun, with no Sync.
    assert looked(client, waiting_run["id"])["state"] == "at_gate"
    # And a Sync afterwards changes nothing.
    before = [task_of(client, t) for t in [*kids, parent, waiting]]
    assert sync(client, project["id"])["last_error"] is None
    assert [task_of(client, t) for t in [*kids, parent, waiting]] == before
    assert looked(client, waiting_run["id"])["state"] == "at_gate"
    assert [w[0] for w in github.writes] == ["create_ready_pull_request", "merge"]


def test_children_in_done_do_not_hold_back_the_merge_and_their_branch_is_not_in_it(
    client: TestClient, project: dict, github: FakeGitHub, claude: Path
) -> None:
    parent, [one, two] = family(client, project, None, None)
    moved(client, two["id"], "done")
    stand_in_claude.script(claude, sequence=[BUILT])

    response = merging(client, parent)

    assert response.status_code == 201, response.text
    done = ended(client, response.json()["id"])
    assert done["state"] == "completed", done
    combine = step_of(done, "combine")["output"]
    assert [c["task_id"] for c in combine["combined"]] == [one["id"]]
    assert step_of(done, "merge")["state"] == "succeeded"
    assert [w[0] for w in github.writes] == ["create_ready_pull_request", "merge"]
    assert task_of(client, parent)["column"] == "done"


def test_a_cancelled_child_skips_the_merge_and_the_task_waits_to_review(
    client: TestClient, project: dict, github: FakeGitHub, claude: Path
) -> None:
    parent, _ = family(client, project, None, None)
    stand_in_claude.script(claude, sequence=[hang(), BUILT])
    run = merging(client, parent).json()
    client.app.state.runs.look()
    wait_for_calls(claude, 1)
    first, *_ = children_of(client, get_run(client, run["id"]))
    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    merge = step_of(done, "merge")
    assert merge["state"] == "skipped"
    assert "left out" in merge["skip_reason"]
    verdict = done["merge_verdict"]
    assert (verdict["ready"], verdict["code"]) == (False, "left_out")
    assert github.writes == []
    assert task_of(client, parent)["column"] != "done"


def test_a_merge_step_in_the_child_workflow_is_skipped_so_the_set_ends_in_one_pull_request(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    workflows: Path,
    claude: Path,
) -> None:
    write_workflow(workflows, "child", CHILD + MERGE)
    parent, kids = family(client, project, None, None)
    stand_in_claude.script(claude, sequence=[BUILT, BUILT])

    response = merging(client, parent)

    done = ended(client, response.json()["id"])
    assert done["state"] == "completed", done
    for child in children_of(client, done):
        merge = step_of(child, "merge")
        assert merge["state"] == "skipped"
        assert "Child Run" in merge["skip_reason"]
        assert child["merge_verdict"] is None  # a Child Run is not judged
    assert done["merge_verdict"]["ready"] is True
    assert [w[0] for w in github.writes] == ["create_ready_pull_request", "merge"]
    assert [task_of(client, t)["column"] for t in [*kids, parent]] == ["done"] * 3


# --- The Tracks (ADR-0088) -----------------------------------------------------------------


def on_hold(client: TestClient, task: dict) -> None:
    """Put the Task on the Track that may not merge without you, of those `lanes` makes."""
    assert assess(client, task["id"], effort="large").status_code == 200


def untriaged(client: TestClient, task: dict) -> None:
    assert client.delete(f"/api/tasks/{task['id']}/assessment").status_code == 200


def refused(client: TestClient, parent: dict, *says: str) -> None:
    """The plan and the confirmation both refuse Merge, and say this."""
    unavailable = plan_of(client, parent["id"])["merge_unavailable"]
    assert unavailable is not None and unavailable["reason"] == "track_off", unavailable
    for part in says:
        assert part in unavailable["message"]
    response = merging(client, parent)
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "merge_unavailable"


def kid_of(client: TestClient, project: dict, parent: dict, title: str) -> dict:
    kid = make_task(client, project["id"], title, body="Do it.", parent_id=parent["id"])
    label(client, kid["id"])
    return kid


def carried_out(client: TestClient, parent: dict, claude: Path, runs: int) -> None:
    """A Run of the Task's Children that combines them and merges nothing."""
    stand_in_claude.script(claude, sequence=[BUILT] * runs)
    response = begin(client, parent["id"], plan_of(client, parent["id"]))
    assert response.status_code == 201, response.text
    assert ended(client, response.json()["id"])["state"] == "completed"


@pytest.mark.parametrize(
    ("spoil", "who", "says"),
    [
        (on_hold, 1, "is on the hold Track"),
        (untriaged, 1, "is untriaged"),
        (on_hold, None, "is on the hold Track"),
    ],
    ids=["child-on-hold", "child-untriaged", "parent-on-hold"],
)
def test_one_task_whose_track_may_not_merge_keeps_merge_from_being_chosen(
    client: TestClient, project: dict, spoil, who: int | None, says: str
) -> None:
    lanes(client, project["id"])
    parent, kids = family(client, project, None, None)
    assert plan_of(client, parent["id"])["merge_unavailable"] is None
    spoiled = parent if who is None else kids[who]

    spoil(client, spoiled)

    refused(client, parent, f"T-{spoiled['id']} {says}")


def test_a_childs_track_taken_away_while_the_run_works_is_seen_at_the_merge(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    claude: Path,
) -> None:
    lanes(client, project["id"])
    parent, [one, two] = family(client, project, None, None)
    stand_in_claude.script(claude, sequence=[BUILT, BUILT])
    answers = []
    git.during_push = lambda: answers.append(assess(client, two["id"], effort="large"))

    response = merging(client, parent)

    assert response.status_code == 201, response.text
    done = ended(client, response.json()["id"])
    assert done["state"] == "completed", done
    merge = step_of(done, "merge")
    assert [a.status_code for a in answers] == [200]
    assert merge["state"] == "skipped", merge
    assert f"T-{two['id']} is on the hold Track" in merge["skip_reason"]
    assert "merge" not in [w[0] for w in github.writes]


def test_a_grandchilds_work_is_asked_for_its_track_too(
    client: TestClient, project: dict, claude: Path
) -> None:
    lanes(client, project["id"])
    parent = make_task(client, project["id"], "the big one")
    child = kid_of(client, project, parent, "half of it")
    grandchild = kid_of(client, project, child, "half of the half")
    carried_out(client, child, claude, 1)
    moved(client, grandchild["id"], "done")
    assert plan_of(client, parent["id"])["merge_unavailable"] is None

    on_hold(client, grandchild)

    refused(client, parent, f"T-{grandchild['id']} is on the hold Track")


def test_a_child_combined_by_an_earlier_run_is_asked_for_its_track_too(
    client: TestClient, project: dict, claude: Path
) -> None:
    lanes(client, project["id"])
    parent, [one, _] = family(client, project, None, None)
    carried_out(client, parent, claude, 2)
    moved(client, one["id"], "done")  # no longer among those to be carried out
    assert plan_of(client, parent["id"])["merge_unavailable"] is None

    on_hold(client, one)

    refused(client, parent, f"T-{one['id']} is on the hold Track")


def test_work_a_child_run_was_stacked_on_is_asked_for_its_track_too(
    client: TestClient, project: dict, claude: Path
) -> None:
    lanes(client, project["id"])
    parent, [first, _] = family(client, project, None, 0)
    # Cancelled before anything is combined: the second's branch holds the first's work.
    stand_in_claude.script(claude, sequence=[BUILT, hang()])
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    deadline = time.monotonic() + 60
    while len(stand_in_claude.calls(claude)) < 2:
        client.app.state.runs.look()
        assert time.monotonic() < deadline, "The second Child Run did not begin."
        time.sleep(0.05)
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    ended(client, run["id"])
    wait_for_supervisor_to_end(client)
    moved(client, first["id"], "done")
    assert plan_of(client, parent["id"])["merge_unavailable"] is None

    on_hold(client, first)

    refused(client, parent, f"T-{first['id']} is on the hold Track")


@pytest.mark.parametrize("deleted", [0, 1], ids=["first-blocker", "second-blocker"])
def test_work_of_a_deleted_task_a_child_run_was_stacked_on_keeps_merge_from_being_chosen(
    client: TestClient, project: dict, claude: Path, deleted: int
) -> None:
    lanes(client, project["id"])
    parent, kids = family(client, project, None, None, 0)
    block(client, kids[2]["id"], kids[1]["id"])
    # Cancelled before anything is combined: the third's branch holds the work of both others.
    stand_in_claude.script(claude, sequence=[BUILT, BUILT, hang()])
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    deadline = time.monotonic() + 60
    while len(stand_in_claude.calls(claude)) < 3:
        client.app.state.runs.look()
        assert time.monotonic() < deadline, "The third Child Run did not begin."
        time.sleep(0.05)
    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    ended(client, run["id"])
    wait_for_supervisor_to_end(client)
    for kid in kids[:2]:
        moved(client, kid["id"], "done")
    assert plan_of(client, parent["id"])["merge_unavailable"] is None

    assert client.delete(f"/api/tasks/{kids[deleted]['id']}").status_code == 204

    refused(client, parent, "a Task that is gone")
    with Session(client.app.state.engine) as db:  # the deleted Run's id is given out again
        stacked = db.exec(select(Run).where(Run.task_id == kids[2]["id"])).one()
        if deleted == 0:
            assert stacked.blocked_by_run_id is not None
            assert db.get(Run, stacked.blocked_by_run_id) is None
            db.add(
                Run(
                    id=stacked.blocked_by_run_id,
                    task_id=kids[1]["id"],
                    workflow_id="child",
                    workflow_name="child",
                    workflow={},
                    task_title="another",
                    state="completed",
                )
            )
            db.commit()
    refused(client, parent, "a Task that is gone")
