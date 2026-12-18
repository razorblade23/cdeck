"""Run children: one confirmation carries out a Parent Task's `ready-for-agent` Child Tasks in the
order their blockers set, and combines their work on its branch (ADR-0037).
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved, sync_later_by_number
from run_helpers import approved_text, dispatch, finished, get_run, retry_run
from sqlmodel import Session
from test_blockers_resolve import resolving as resolving_blockers
from test_combine_resolutions import resolving
from test_combine_steps import ended, step_of
from test_delegate_steps import (
    CHILD,
    SUMMARY,
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    hang,
)
from test_gate_steps import answer
from test_join_steps import settle
from test_projects import make_project
from test_several_blockers import stored
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import run_once, updated

from cdeck.workflows.models import Run

REPO = "org/team"
AGENT = {"X-Cdeck-Author": "agent"}
BUILT = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
MARK = "cdeck:run-children"


def label(client: TestClient, task_id: int, name: str = "ready-for-agent") -> None:
    assert client.post(f"/api/tasks/{task_id}/labels", json={"name": name}).status_code in (
        200,
        201,
    )


def unlabel(client: TestClient, task_id: int, name: str = "ready-for-agent") -> None:
    response = client.delete(f"/api/tasks/{task_id}/labels", params={"name": name})
    assert response.status_code == 200, response.text


def block(client: TestClient, task_id: int, blocker_id: int) -> None:
    response = client.post(f"/api/tasks/{task_id}/blockers", json={"blocker_id": blocker_id})
    assert response.status_code in (200, 201), response.text


def plan_of(client: TestClient, task_id: int) -> dict:
    response = client.get(f"/api/tasks/{task_id}/run-children")
    assert response.status_code == 200, response.text
    return response.json()


def begin(
    client: TestClient,
    task_id: int,
    plan: dict,
    workflow_id: str = "child",
    resolve: bool | None = None,
    **kwargs,
):
    body: dict = {"workflow_id": workflow_id, "digest": plan["digest"]}
    if resolve is not None:
        body["resolve_conflicts"] = resolve
    return client.post(f"/api/tasks/{task_id}/run-children", json=body, **kwargs)


def reasons_of(plan: dict) -> dict[int, str]:
    return {o["task_id"]: o["reason"] for o in plan["left_out"]}


@pytest.fixture
def project(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    found = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "child", CHILD)
    return updated(client, found["id"], parallel_sessions=True)


def family(client: TestClient, project: dict, *blockers: int | None) -> tuple[dict, list[dict]]:
    """A Parent Task and a ready Child Task for each entry: it is blocked by the one at that
    place (from 0) unless the entry is None.
    """
    parent = make_task(client, project["id"], "the big one")
    kids = []
    for n, blocked_by in enumerate(blockers):
        kid = make_task(
            client, project["id"], f"piece {n}", body=f"Do {n}.", parent_id=parent["id"]
        )
        label(client, kid["id"])
        if blocked_by is not None:
            block(client, kid["id"], kids[blocked_by]["id"])
        kids.append(kid)
    return parent, kids


def test_the_plan_lists_the_children_with_their_text_in_blocker_order(
    client: TestClient, project: dict
) -> None:
    # Made first, but built on the second, so it comes after it.
    parent = make_task(client, project["id"], "the big one")
    first = make_task(client, project["id"], "first", body="One.", parent_id=parent["id"])
    second = make_task(client, project["id"], "second", body="Two.", parent_id=parent["id"])
    third = make_task(client, project["id"], "third", parent_id=parent["id"])
    for kid in (first, second, third):
        label(client, kid["id"])
    block(client, first["id"], second["id"])
    block(client, third["id"], first["id"])
    block(client, third["id"], second["id"])

    plan = plan_of(client, parent["id"])

    assert plan["refusal"] is None and plan["left_out"] == []
    assert [c["task_id"] for c in plan["children"]] == [second["id"], first["id"], third["id"]]
    assert [c["blocked_by"] for c in plan["children"]] == [
        [],
        [second["id"]],
        sorted([first["id"], second["id"]]),
    ]
    assert plan["children"][1]["title"] == "first" and plan["children"][1]["body"] == "One."
    assert [w["id"] for w in plan["workflows"]] == ["child"]


def test_children_left_out_each_say_why(
    client: TestClient, project: dict, session_host: FakeSessionHost, claude: Path
) -> None:
    parent, kids = family(client, project, None, None, None, None, None, None, None)
    ready, plain, done, live, running, nested, outside = kids
    unlabel(client, plain["id"])
    moved(client, done["id"], "done")
    session_host.open(live["id"])
    other = make_task(client, project["id"], "elsewhere")
    block(client, outside["id"], other["id"])
    grand = make_task(client, project["id"], "grandchild", parent_id=nested["id"])
    assert grand["parent_id"] == nested["id"]
    stand_in_claude.script(claude, sequence=[hang()])
    assert dispatch(client, running["id"], "child").status_code == 201

    plan = plan_of(client, parent["id"])

    assert [c["task_id"] for c in plan["children"]] == [ready["id"]]
    assert reasons_of(plan) == {
        plain["id"]: "not_ready",
        done["id"]: "in_done",
        live["id"]: "live_session",
        running["id"]: "unfinished_run",
        nested["id"]: "has_open_children",
        outside["id"]: "blocked_outside",
    }


def test_a_child_with_a_claim_is_left_out(
    client: TestClient, project: dict, session_host: FakeSessionHost
) -> None:
    parent, [kid] = family(client, project, None)
    holder = make_task(client, project["id"], "holder")
    session_host.open(holder["id"])
    response = client.post(
        f"/api/tasks/{kid['id']}/claim",
        headers={"X-Cdeck-Session": str(holder["id"]), **AGENT},
    )
    assert response.status_code == 200, response.text

    plan = plan_of(client, parent["id"])

    assert reasons_of(plan) == {kid["id"]: "claimed"}


def test_leaving_one_out_leaves_out_those_that_depend_on_it_naming_the_cause(
    client: TestClient, project: dict
) -> None:
    parent, kids = family(client, project, None, 0, 1, None)
    unlabel(client, kids[0]["id"])

    plan = plan_of(client, parent["id"])

    assert [c["task_id"] for c in plan["children"]] == [kids[3]["id"]]
    assert reasons_of(plan) == {
        kids[0]["id"]: "not_ready",
        kids[1]["id"]: "blocked_by_left_out",
        kids[2]["id"]: "blocked_by_left_out",
    }
    [second] = [o for o in plan["left_out"] if o["task_id"] == kids[1]["id"]]
    assert f"T-{kids[0]['id']}" in second["message"] and "Label" in second["message"]


def test_a_blocker_in_done_adds_no_base_and_does_not_hold_the_child_back(
    client: TestClient, project: dict
) -> None:
    parent, kids = family(client, project, None, 0)
    moved(client, kids[0]["id"], "done")

    plan = plan_of(client, parent["id"])

    assert [c["task_id"] for c in plan["children"]] == [kids[1]["id"]]
    assert plan["children"][0]["blocked_by"] == []


def test_only_workflows_a_delegate_step_may_name_that_run_on_every_child_are_offered(
    client: TestClient, project: dict, workflows: Path
) -> None:
    write_workflow(workflows, "nested", CHILD + "  - {id: j, type: join, delegate: x}\n")
    delegating = CHILD.replace("name: Child flow\n", "") + (
        "  - {id: hand, type: delegate, tasks: build, workflow: child, approved_by: build}\n"
    )
    write_workflow(workflows, "delegating", delegating)
    write_workflow(workflows, "elsewhere", CHILD.replace("[mine]", "[other]"))
    write_workflow(
        workflows, "tracked", CHILD.replace("    type: agent\n", "    type: agent\n    track: {}\n")
    )
    parent, _ = family(client, project, None)

    plan = plan_of(client, parent["id"])

    assert [w["id"] for w in plan["workflows"]] == ["child"]


def test_a_workflow_with_an_issue_step_is_ruled_out_by_a_local_child(
    client: TestClient, project: dict, workflows: Path
) -> None:
    write_workflow(
        workflows,
        "commenting",
        CHILD + "  - {id: say, type: issue, comment: hello}\n",
    )
    parent, _ = family(client, project, None)

    plan = plan_of(client, parent["id"])

    assert [w["id"] for w in plan["workflows"]] == ["child"]


def test_the_plan_digest_changes_with_the_text_the_labels_and_the_blockers(
    client: TestClient, project: dict
) -> None:
    parent, [one, two] = family(client, project, None, None)
    before = plan_of(client, parent["id"])["digest"]
    assert plan_of(client, parent["id"])["digest"] == before

    client.patch(f"/api/tasks/{one['id']}", json={"body": "Different."})
    after_text = plan_of(client, parent["id"])["digest"]
    label(client, one["id"], "backend")
    after_label = plan_of(client, parent["id"])["digest"]
    block(client, two["id"], one["id"])
    after_blocker = plan_of(client, parent["id"])["digest"]

    assert len({before, after_text, after_label, after_blocker}) == 4


def test_it_is_refused_where_parallel_sessions_are_off(client: TestClient, project: dict) -> None:
    parent, _ = family(client, project, None)
    updated(client, project["id"], parallel_sessions=False)

    plan = plan_of(client, parent["id"])

    assert plan["refusal"]["reason"] == "parallel_sessions_off"
    response = begin(client, parent["id"], plan)
    assert response.status_code == 409
    assert response.json()["reason"] == "parallel_sessions_off"


def test_it_is_refused_where_the_parent_has_an_unfinished_run(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, _ = family(client, project, None)
    stand_in_claude.script(claude, sequence=[hang()])
    assert dispatch(client, parent["id"], "child").status_code == 201

    plan = plan_of(client, parent["id"])

    assert plan["refusal"]["reason"] == "run_unfinished"
    assert begin(client, parent["id"], plan).json()["reason"] == "run_unfinished"


def test_it_is_refused_where_the_parent_task_is_blocked(client: TestClient, project: dict) -> None:
    parent, _ = family(client, project, None)
    first = make_task(client, project["id"], "first this")
    block(client, parent["id"], first["id"])

    plan = plan_of(client, parent["id"])

    assert plan["refusal"]["reason"] == "task_blocked"
    response = begin(client, parent["id"], plan)
    assert response.status_code == 409
    assert response.json()["reason"] == "task_blocked"


def test_it_is_refused_where_nothing_can_be_carried_out_and_each_child_says_why(
    client: TestClient, project: dict
) -> None:
    parent, [kid] = family(client, project, None)
    unlabel(client, kid["id"])

    plan = plan_of(client, parent["id"])

    assert plan["refusal"]["reason"] == "nothing_to_run"
    assert reasons_of(plan) == {kid["id"]: "not_ready"}
    assert begin(client, parent["id"], plan).json()["reason"] == "nothing_to_run"


def test_an_agent_cannot_begin_it(client: TestClient, project: dict) -> None:
    parent, _ = family(client, project, None)

    response = begin(client, parent["id"], plan_of(client, parent["id"]), headers=AGENT)

    assert response.status_code == 403
    assert client.get(f"/api/tasks/{parent['id']}/runs").json() == []


def test_nothing_can_dispatch_the_definition_by_name(client: TestClient, project: dict) -> None:
    parent, _ = family(client, project, None)

    response = dispatch(client, parent["id"], MARK)

    assert response.status_code == 404
    assert client.get("/api/workflows").status_code == 200
    names = [w["id"] for w in client.get("/api/workflows").json()]
    assert MARK not in names


def test_begin_is_refused_with_plan_changed_when_anything_shown_changed(
    client: TestClient, project: dict
) -> None:
    parent, [one, two] = family(client, project, None, None)
    plan = plan_of(client, parent["id"])
    unlabel(client, two["id"])

    response = begin(client, parent["id"], plan)

    assert response.status_code == 409
    assert response.json()["reason"] == "plan_changed"
    assert client.get(f"/api/tasks/{parent['id']}/runs").json() == []


def test_begin_is_refused_for_a_workflow_that_is_not_offered(
    client: TestClient, project: dict
) -> None:
    parent, _ = family(client, project, None)

    response = begin(client, parent["id"], plan_of(client, parent["id"]), "nope")

    assert response.status_code == 409
    assert response.json()["reason"] == "workflow_not_offered"


def test_a_chain_of_children_is_carried_out_in_order_and_combined(
    client: TestClient, project: dict, git: FakeGit, tmp_path: Path, claude: Path
) -> None:
    parent, kids = family(client, project, None, 0, None)
    stand_in_claude.script(claude, sequence=[BUILT, BUILT, BUILT])
    plan = plan_of(client, parent["id"])

    response = begin(client, parent["id"], plan)

    assert response.status_code == 201, response.text
    run = response.json()
    assert (run["workflow_id"], run["workflow_name"]) == (MARK, "Run children")
    assert [o["type"] for o in run["outline"]] == ["delegate", "join", "combine", "notify"]
    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    children = children_of(client, done)
    assert [c["task_id"] for c in children] == [k["id"] for k in kids]
    assert all(c["state"] == "completed" for c in children)
    # The Approval is the confirmation, for the Parent Run and every Child Run.
    for child in children:
        assert child["approval"]["gate"] == "run_children"
        assert child["parent"]["workflow_name"] == "Run children"
    assert children[1]["blocked_by_run_id"] == children[0]["id"]
    combine = step_of(done, "combine")["output"]
    assert [c["task_id"] for c in combine["combined"]] == [k["id"] for k in kids]
    assert combine["left_out"] == []
    assert plan_of(client, parent["id"])["refusal"] is None


def test_each_child_run_holds_the_text_that_was_shown_not_what_came_after(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, [one, two] = family(client, project, None, 0)
    client.post(f"/api/tasks/{one['id']}/notes", json={"text": "Shown note."})
    stand_in_claude.script(claude, sequence=[hang(), BUILT])
    plan = plan_of(client, parent["id"])
    run = begin(client, parent["id"], plan).json()
    client.app.state.runs.look()
    client.patch(f"/api/tasks/{two['id']}", json={"body": "Changed after."})
    client.post(f"/api/tasks/{two['id']}/notes", json={"text": "Added after."})

    children = children_of(client, get_run(client, run["id"]))

    with Session(client.app.state.engine) as db:
        held = [db.get(Run, c["id"]) for c in children]
    assert held[0].task_title == "piece 0"
    assert [n["text"] for n in held[0].task_notes] == ["Shown note."]
    assert held[1].task_body == "Do 1." and held[1].task_notes == []


def test_the_last_choice_in_the_project_is_offered_first_next_time(
    client: TestClient, project: dict, workflows: Path, claude: Path
) -> None:
    write_workflow(workflows, "alpha", CHILD)
    write_workflow(workflows, "zulu", CHILD)
    parent, _ = family(client, project, None)
    stand_in_claude.script(claude, sequence=[hang()])
    plan = plan_of(client, parent["id"])
    assert [w["id"] for w in plan["workflows"]] == ["alpha", "child", "zulu"]

    run = begin(client, parent["id"], plan, "zulu").json()
    client.post(f"/api/runs/{run['id']}/cancel")
    ended(client, run["id"])

    assert [w["id"] for w in plan_of(client, parent["id"])["workflows"]] == [
        "zulu",
        "alpha",
        "child",
    ]


def test_cancel_cancels_the_children_as_for_any_parent_run(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, _ = family(client, project, None, 0)
    stand_in_claude.script(claude, sequence=[hang(), BUILT])
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    client.app.state.runs.look()

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code in (200, 204)

    done = ended(client, run["id"])
    assert done["state"] == "cancelled"
    assert {c["state"] for c in children_of(client, done)} == {"cancelled"}


def test_a_linked_child_holds_its_issue_with_its_comments_and_is_refused_if_that_changed(
    client: TestClient, tmp_path: Path, workflows: Path, github: FakeGitHub, claude: Path
) -> None:
    github.open_issue(REPO, 7, "linked piece", body="From the Issue.")
    found = make_project(client, tmp_path, "mine", github_repo=REPO)
    write_workflow(workflows, "child", CHILD)
    updated(client, found["id"], parallel_sessions=True)
    linked = sync_later_by_number(client, found["id"])[7]
    parent = make_task(client, found["id"], "the big one")
    assert (
        client.put(f"/api/tasks/{linked['id']}/parent", json={"parent_id": parent["id"]})
    ).status_code == 200
    label(client, linked["id"])
    stand_in_claude.script(claude, sequence=[hang()])
    plan = plan_of(client, parent["id"])
    [child] = plan["children"]
    assert (child["issue_number"], child["body"]) == (7, "From the Issue.")

    github.comment(REPO, 7, "A new Comment.")  # after the plan was shown

    response = begin(client, parent["id"], plan)
    assert response.status_code == 409
    assert response.json()["reason"] == "plan_changed"

    plan = plan_of(client, parent["id"])
    [shown] = plan["children"]
    assert [c["text"] for c in shown["comments"]] == ["A new Comment."]
    run = begin(client, parent["id"], plan).json()
    client.app.state.runs.look()
    [held] = children_of(client, get_run(client, run["id"]))
    text = client.get(f"/api/runs/{held['id']}/text").json()
    assert (held["issue_number"], text["body"]) == (7, "From the Issue.")
    assert [c["text"] for c in text["comments"]] == ["A new Comment."]


BROKEN = {"lines": [stand_in_claude.init(), stand_in_claude.result({"wrong": 1})]}


def conflict_on_combining(client: TestClient, git: FakeGit, tmp_path: Path, kids: list[dict]):
    """Have the Combine step meet a conflict in the last Child Task's work, once."""

    def conflict() -> None:
        branch = client.get(f"/api/tasks/{kids[-1]['id']}").json()["worktree_branch"]
        git.conflicts[git.branches_of(tmp_path)[branch]] = ["a.txt"]

    git.during_merge = conflict


def test_retrying_a_child_run_that_failed_carries_the_whole_run_on_to_the_end(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, kids = family(client, project, None, 0)
    stand_in_claude.script(claude, sequence=[BROKEN])
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    client.app.state.runs.look()
    first = children_of(client, get_run(client, run["id"]))[0]
    assert ended(client, first["id"])["state"] == "failed"

    stand_in_claude.script(claude, sequence=[BUILT, BUILT])
    retried = retry_run(client, first["id"])
    assert retried.status_code == 200, retried.text

    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    assert {c["state"] for c in children_of(client, done)} == {"completed"}
    combine = step_of(done, "combine")["output"]
    assert [c["task_id"] for c in combine["combined"]] == [k["id"] for k in kids]


def test_retry_of_the_parent_run_after_a_combine_conflict_needs_the_approved_text_and_carries_on(
    client: TestClient, project: dict, git: FakeGit, tmp_path: Path, claude: Path
) -> None:
    parent, kids = family(client, project, None, None)
    stand_in_claude.script(claude, sequence=[BUILT, BUILT])
    conflict_on_combining(client, git, tmp_path, kids)
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    failed = ended(client, run["id"])
    assert failed["state"] == "failed", failed
    assert step_of(failed, "combine")["failure_reason"] == "combine_conflict"
    git.conflicts.clear()

    refused = client.post(f"/api/runs/{run['id']}/retry", json={})
    assert refused.status_code == 422, refused.text
    assert refused.json()["reason"] == "approval_required"
    retried = retry_run(client, run["id"])
    assert retried.status_code == 200, retried.text

    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    assert [c["task_id"] for c in step_of(done, "combine")["output"]["combined"]] == [
        k["id"] for k in kids
    ]


def test_accept_of_the_parent_run_is_not_offered_for_a_combine_conflict(
    client: TestClient, project: dict, git: FakeGit, tmp_path: Path, claude: Path
) -> None:
    parent, kids = family(client, project, None, None)
    stand_in_claude.script(claude, sequence=[BUILT, BUILT])
    conflict_on_combining(client, git, tmp_path, kids)
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    assert ended(client, run["id"])["state"] == "failed"

    body = {"approved": approved_text(parent["title"], parent["body"])}
    response = client.post(f"/api/runs/{run['id']}/accept", json=body)

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "accept_not_offered"


def get_run_row(client: TestClient, run_id: int) -> Run:
    with Session(client.app.state.engine) as db:
        found = db.get(Run, run_id)
        assert found is not None
        db.expunge(found)
        return found


def combine_of(client: TestClient, run_id: int) -> dict:
    return next(s for s in get_run_row(client, run_id).workflow["steps"] if s["id"] == "combine")


@pytest.mark.parametrize("resolve", [None, False, True])
def test_the_run_lets_an_agent_resolve_conflicts_only_if_you_said_so(
    client: TestClient, project: dict, claude: Path, resolve: bool | None
) -> None:
    parent, _ = family(client, project, None)
    stand_in_claude.script(claude, sequence=[BUILT])
    plan = plan_of(client, parent["id"])

    started = begin(client, parent["id"], plan, resolve=resolve)

    assert started.status_code == 201, started.text
    run = started.json()
    expected = {"id": "combine", "type": "combine", "join": "join"}
    assert combine_of(client, run["id"]) == expected | ({"resolve": {}} if resolve else {})
    assert run["gate_count"] == 0  # the Gate that may follow is not one of the Workflow's
    assert plan_of(client, parent["id"])["digest"] == plan["digest"]
    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    assert "resolve" not in str(client.get(f"/api/projects/{project['id']}").json())


def test_with_the_checkbox_an_agent_resolves_a_conflict_and_a_retry_keeps_that(
    client: TestClient, project: dict, git: FakeGit, tmp_path: Path, claude: Path
) -> None:
    parent, kids = family(client, project, None, None)
    stand_in_claude.script(
        claude,
        sequence=[BUILT, BUILT, resolving("a.txt", outcome="cannot_resolve"), resolving("a.txt")],
    )
    conflict_on_combining(client, git, tmp_path, kids)
    run = begin(client, parent["id"], plan_of(client, parent["id"]), resolve=True).json()
    failed = ended(client, run["id"])
    assert step_of(failed, "combine")["failure_reason"] == "combine_conflict"

    assert retry_run(client, run["id"]).status_code == 200

    at_gate = settle(client, run["id"], "at_gate")
    assert "a.txt" in at_gate["gate"]["message"]
    assert answer(client, run["id"], "go").status_code == 200
    done = get_run(client, run["id"])
    assert done["state"] == "completed"
    assert [r["files"] for r in step_of(done, "combine")["output"]["resolved"]] == [["a.txt"]]
    assert combine_of(client, run["id"])["resolve"] == {}


@pytest.mark.parametrize("resolve", [False, True])
def test_the_checkbox_also_has_an_agent_resolve_a_child_runs_blocker_conflict_with_no_gate(
    client: TestClient,
    project: dict,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    claude: Path,
    resolve: bool,
) -> None:
    git.make_repository(tmp_path)
    git.agent_commits = True
    parent, kids = family(client, project, None, None, None)
    for blocker in kids[:2]:
        block(client, kids[2]["id"], blocker["id"])
    stand_in_claude.script(claude, sequence=[BUILT, BUILT, resolving_blockers("a.txt"), BUILT])
    plan = plan_of(client, parent["id"])

    started = begin(client, parent["id"], plan, resolve=resolve)
    assert started.status_code == 201, started.text
    run = started.json()
    delegate = next(
        s for s in get_run_row(client, run["id"]).workflow["steps"] if s["id"] == "delegate"
    )
    assert ("resolve" in delegate, delegate.get("resolve")) == (resolve, {} if resolve else None)
    assert plan_of(client, parent["id"])["digest"] == plan["digest"]
    client.app.state.runs.look()
    first, second, last = children_of(client, get_run(client, run["id"]))
    settle(client, first["id"], "completed")
    session_host.open(kids[2]["id"])  # holds the last Child Run back until the clash is set
    done = settle(client, second["id"], "completed")
    git.conflicts[stored(client, done).end_commit or ""] = ["a.txt"]
    session_host.end(kids[2]["id"])

    child = settle(client, last["id"], "completed" if resolve else "failed")

    blockers = step_of(child, "cdeck:blockers") if resolve else None
    if resolve:
        assert blockers is not None and blockers["state"] == "succeeded"
        assert child["gate"] is None
    else:
        [failed] = [s for s in child["steps"] if s["state"] == "failed"]
        assert failed["failure_reason"] == "blockers_conflict"


def test_a_child_that_had_a_worktree_before_still_starts_from_its_blockers_work(
    client: TestClient, project: dict, git: FakeGit, tmp_path: Path, claude: Path
) -> None:
    git.agent_commits = True
    parent, kids = family(client, project, None, 0)
    stand_in_claude.script(claude, sequence=[BUILT] * 3)
    # The second Child Task was worked on before: it has a Worktree and a branch of its own.
    client.delete(f"/api/tasks/{kids[1]['id']}/blockers/{kids[0]['id']}")
    earlier = dispatch(client, kids[1]["id"], "child").json()
    finished(client, earlier["id"])
    block(client, kids[1]["id"], kids[0]["id"])

    started = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    done = ended(client, started["id"])

    first, second = children_of(client, done)
    assert (first["state"], second["state"]) == ("completed", "completed"), (first, second)
    branch = client.get(f"/api/tasks/{kids[1]['id']}").json()["worktree_branch"]
    first_commit = get_run_row(client, first["id"]).end_commit
    assert done["state"] == "completed", done
    assert git.branch_contains(str(tmp_path), branch, first_commit)
    assert get_run_row(client, second["id"]).base is not None


def test_deleting_the_task_of_a_failed_blocker_cancels_what_builds_on_it(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, kids = family(client, project, None, 0)
    broken = {"lines": [stand_in_claude.init()], "exit_code": 1}
    stand_in_claude.script(claude, sequence=[broken, BUILT, BUILT])
    started = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    client.app.state.runs.look()
    first, second = children_of(client, started)
    settle(client, first["id"], "failed")

    deleted = client.delete(f"/api/tasks/{kids[0]['id']}", params={"discard_unfinished": True})

    assert deleted.status_code == 204, deleted.text
    gone = get_run(client, second["id"])
    assert (gone["state"], gone["cancelled_by"]) == ("cancelled", "blocker_cancelled")
    assert ended(client, started["id"])["state"] == "completed"  # the Join goes on without them


def test_the_child_workflow_is_the_one_that_was_confirmed_not_what_its_file_became(
    client: TestClient, project: dict, claude: Path, workflows: Path
) -> None:
    parent, _ = family(client, project, None)
    stand_in_claude.script(claude, sequence=[BUILT])
    started = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    write_workflow(workflows, "child", CHILD.replace("Build", "DESTROY"))

    done = ended(client, started["id"])

    [child] = children_of(client, done)
    assert done["state"] == "completed", done
    assert "DESTROY" not in str(get_run_row(client, child["id"]).workflow)


def test_finishing_the_task_of_a_failed_child_gives_it_up_and_the_parent_goes_on(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, kids = family(client, project, None, 0, None)
    broken = {"lines": [stand_in_claude.init()], "exit_code": 1}
    stand_in_claude.script(claude, sequence=[broken, BUILT, BUILT])
    started = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    client.app.state.runs.look()
    first, second, third = children_of(client, started)
    settle(client, first["id"], "failed")
    settle(client, third["id"], "completed")

    finish = client.post(f"/api/tasks/{kids[0]['id']}/finish", json={"wontfix": True})

    assert finish.status_code == 200, finish.text
    done = ended(client, started["id"])
    states = [c["state"] for c in children_of(client, done)]
    assert states == ["cancelled", "cancelled", "completed"]
    given_up, dependant, _ = children_of(client, done)
    assert (given_up["cancelled_by"], dependant["cancelled_by"]) == (
        "given_up",
        "blocker_cancelled",
    )
    assert done["state"] == "completed", done


def test_the_parent_run_never_waits_for_an_unmerged_blocker_of_its_task(
    client: TestClient,
    project: dict,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    claude: Path,
) -> None:
    git.make_repository(tmp_path)
    parent, _ = family(client, project, None)
    blocker = make_task(client, project["id"], "earlier")
    git.commit(run_once(client, session_host, blocker["id"]))
    block(client, parent["id"], blocker["id"])
    assert (
        client.post(f"/api/tasks/{blocker['id']}/finish", json={}, headers=AGENT).status_code == 200
    )
    stand_in_claude.script(claude, sequence=[BUILT])

    response = begin(client, parent["id"], plan_of(client, parent["id"]))

    assert response.status_code == 201, response.text
    run = get_run(client, response.json()["id"])
    assert run["queued_for"] != "task_blocked" and run["held_by"] == []
    assert run["steps"] != []


def test_removing_a_link_between_children_asks_nothing_of_their_child_runs(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, kids = family(client, project, None, 0)
    stand_in_claude.script(claude, sequence=[hang(), BUILT])
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    client.app.state.runs.look()
    queued = [c for c in children_of(client, get_run(client, run["id"])) if c["state"] == "queued"]
    assert [c["task_id"] for c in queued] == [kids[1]["id"]]

    removed = client.delete(f"/api/tasks/{kids[1]['id']}/blockers/{kids[0]['id']}")

    assert removed.status_code == 200, removed.text
    assert get_run(client, queued[0]["id"])["state"] == "queued"


def test_moving_a_wontfix_child_to_done_asks_nothing_of_the_child_runs_it_blocks(
    client: TestClient, project: dict, claude: Path
) -> None:
    parent, kids = family(client, project, None, 0)
    stand_in_claude.script(claude, sequence=[hang(), BUILT])
    run = begin(client, parent["id"], plan_of(client, parent["id"])).json()
    client.app.state.runs.look()
    queued = [c for c in children_of(client, get_run(client, run["id"])) if c["state"] == "queued"]
    assert [c["task_id"] for c in queued] == [kids[1]["id"]]
    labelled = client.post(f"/api/tasks/{kids[0]['id']}/labels", json={"name": "wontfix"})
    assert labelled.status_code == 200, labelled.text

    moved = client.post(f"/api/tasks/{kids[0]['id']}/move", json={"column": "done", "position": 0})

    assert moved.status_code == 200, moved.text
    assert get_run(client, queued[0]["id"])["cancelled_by"] != "blocker_dropped"
