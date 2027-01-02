"""A blocker suggestion (ADR-0089): where Triage suggests that a Task is Blocked by another, its Run
waits at the Gate cdeck adds for suggestions, to add the blocker or go on without it. The Task goes
to its Track either way.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run
from test_blockers import block, unblock
from test_close_suggestion import (
    SUGGESTING,
    answer,
    answered,
    by_cdeck,
    delete,
    finish,
    said,
    says,
    suggesting,
    triage,
)
from test_follow_on_notes import held_notes
from test_intake import read, runs_of, waiting
from test_other_tasks import change, intake_task
from test_take_on import taken
from test_tasks import make_task
from track_helpers import add_kinds, assess, pick, project_of
from workflow_helpers import minimal, write_workflow
from worktree_helpers import switched_on


def blockers_of(client: TestClient, task: dict) -> list[int]:
    return [b["number"] for b in read(client, task["id"])["blocked_by"]]


def effects(run: dict) -> dict[str, str]:
    return {e["answer"]: e["effect"] for e in run["gate"]["effects"]}


def assert_went_on_without_a_gate(client: TestClient, task: dict, run: dict) -> None:
    assert run["state"] == "completed", run
    assert run["suggestion"] is None
    assert read(client, task["id"])["effort"] == "small"
    assert run["follow_on"] is not None


def triage_blocked_meanwhile(client: TestClient, task: dict, *blockers: dict) -> dict:
    """Triage the Task, which is Blocked by these while Triage works: a Run on a Task that is
    Blocked already is Queued instead.
    """
    run = dispatched(client, task["id"], "triage")
    for blocker in blockers:
        assert block(client, task["id"], blocker["id"]).is_success
    return finished(client, run["id"])


def waits_for_blocker(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> tuple[dict, dict, dict, dict]:
    project, task = suggesting(client, tmp_path, workflows)
    first = make_task(client, project["id"], "First")
    says(claude, said("blocked", first["number"]))
    run = triage(client, task)
    assert run["state"] == "at_gate", run
    return project, task, first, run


# --- When it counts -------------------------------------------------------------------------


def test_an_open_task_that_may_block_makes_a_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, first, run = waits_for_blocker(client, tmp_path, workflows, claude)

    suggestion = run["suggestion"]
    assert (suggestion["value"], suggestion["reason"]) == ("blocked", "It is there.")
    [related] = suggestion["related"]
    assert (related["number"], related["title"], related["column"]) == (
        first["number"],
        "First",
        "later",
    )
    assert suggestion["assessment"] == {"kind": "technical", "effort": "small", "areas": []}
    assert (suggestion["track"], suggestion["answer"]) == ("small", None)
    assert run["gate"]["step_key"] == "cdeck:suggestion"
    assert run["gate"]["answers"] == ["accept", "refuse"]
    said_at_gate = " ".join([run["gate"]["message"], *effects(run).values()])
    assert "blocked by" in run["gate"]["message"]
    assert "wontfix" not in said_at_gate and "finish" not in said_at_gate
    assert "Adds the blocker" in effects(run)["accept"]
    now = read(client, task["id"])
    assert (now["kind"], now["effort"]) == (None, None)
    assert now["suggestion"] == suggestion
    assert by_cdeck(client, task) == ["In chapter 3."]
    assert blockers_of(client, task) == []
    [item] = client.get("/api/desk").json()["needs_you"]
    assert item["suggestion"] == suggestion


@pytest.mark.parametrize(
    "case", ["nothing", "itself", "done", "intake", "blocked_already", "circle", "parent", "child"]
)
def test_with_none_that_may_block_the_task_goes_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, case: str
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Other")
    related = [other["number"]]
    if case == "nothing":
        related = [999]
    elif case == "itself":
        related = [task["number"]]
    elif case == "done":
        finish(client, other)
    elif case == "intake":
        related = [intake_task(client, project, "Parked")["number"]]
    elif case == "circle":
        between = make_task(client, project["id"], "Between")
        assert block(client, between["id"], task["id"]).is_success
        assert block(client, other["id"], between["id"]).is_success
    elif case == "parent":
        change(client, task, parent_id=other["id"])
    elif case == "child":
        change(client, other, parent_id=task["id"])
    says(claude, said("blocked", *related))

    if case == "blocked_already":
        run = triage_blocked_meanwhile(client, task, other)
    else:
        run = triage(client, task)

    if case == "blocked_already":  # its Follow-on Run waits for the blocker it has
        assert run["state"] == "completed", run
        assert run["suggestion"] is None
        assert blockers_of(client, task) == [other["number"]]
    else:
        assert_went_on_without_a_gate(client, task, run)
        assert blockers_of(client, task) == []


def test_only_those_that_may_block_are_listed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    held, done, free = (make_task(client, project["id"], t) for t in ("Held", "Done", "Free"))
    finish(client, done)
    says(claude, said("blocked", held["number"], done["number"], free["number"]))

    run = triage_blocked_meanwhile(client, task, held)

    assert [t["number"] for t in run["suggestion"]["related"]] == [free["number"]]


def test_an_escalate_ignores_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Other")
    assert assess(client, task["id"], effort="small").is_success
    says(claude, said("blocked", other["number"], outcome="escalate"))

    run = triage(client, task)

    assert run["state"] == "completed", run
    assert run["suggestion"] is None


# --- Accept ---------------------------------------------------------------------------------


def test_accepting_adds_your_blocker_and_the_follow_on_run_waits_for_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task, first, run = waits_for_blocker(client, tmp_path, workflows, claude)

    run = answered(client, run, "accept", note="After the first one.")

    assert run["state"] == "completed"
    assert run["suggestion"]["answer"] == "accept"
    assert blockers_of(client, task) == [first["number"]]
    now = read(client, task["id"])
    assert (now["kind"], now["effort"], now["assessment_source"]) == (
        "technical",
        "small",
        "triage",
    )
    assert now["column"] != "done"
    assert now["suggestion"] is None
    assert by_cdeck(client, first) == []
    follow = get_run(client, run["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["approval"]) == ("small", None)
    assert (follow["state"], follow["queued_for"]) == ("queued", "task_blocked"), follow
    [carried] = [t for _, t in held_notes(client, follow["id"]) if "After the first" in t]
    assert "Note at Gate cdeck:suggestion (accept): After the first one." in carried

    finish(client, first)

    assert finished(client, follow["id"])["state"] != "queued"


def test_a_task_that_took_the_blocker_and_is_finished_does_not_say_a_suggestion_closed_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    first = make_task(client, project["id"], "First")
    says(claude, said("blocked", first["number"], kind="human"))  # no Run follows this one
    run = answered(client, triage(client, task), "accept")
    assert run["follow_on"] is None

    finish(client, first)
    finish(client, task)

    assert read(client, task["id"])["suggestion"] is None


def test_accepting_leaves_out_the_tasks_that_are_gone_or_done(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    gone, done, free = (make_task(client, project["id"], t) for t in ("Gone", "Done", "Free"))
    says(claude, said("blocked", gone["number"], done["number"], free["number"]))
    run = triage(client, task)
    delete(client, gone)
    finish(client, done)

    run = answered(client, run, "accept")

    assert [t["number"] for t in run["suggestion"]["related"]] == [free["number"]]
    assert blockers_of(client, task) == [free["number"]]


@pytest.mark.parametrize("how", ["deleted", "done"])
def test_accepting_with_every_blocker_gone_or_done_goes_on_without_one(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, how: str
) -> None:
    _, task, first, run = waits_for_blocker(client, tmp_path, workflows, claude)
    delete(client, first) if how == "deleted" else finish(client, first)

    run = answered(client, run, "accept")

    assert run["state"] == "completed"
    assert run["suggestion"]["related"] == []
    assert blockers_of(client, task) == []
    assert get_run(client, run["follow_on"]["run_id"])["state"] != "queued"


def test_a_blocker_added_meanwhile_is_not_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, first, run = waits_for_blocker(client, tmp_path, workflows, claude)
    assert block(client, task["id"], first["id"]).is_success

    assert answered(client, run, "accept")["state"] == "completed"
    assert blockers_of(client, task) == [first["number"]]


def test_a_blocker_that_can_no_longer_be_added_is_named_and_nothing_changes(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    fine, loops = (make_task(client, project["id"], t) for t in ("Fine", "Loops"))
    says(claude, said("blocked", fine["number"], loops["number"]))
    run = triage(client, task)
    assert "blockers" in effects(run)["accept"]
    assert block(client, loops["id"], task["id"]).is_success

    refused = answer(client, run, "accept")

    assert refused.is_client_error, refused.text
    assert refused.json()["reason"] == "blocker_loop"
    assert f"T-{loops['number']}" in refused.json()["message"]
    assert get_run(client, run["id"])["state"] == "at_gate"
    assert blockers_of(client, task) == []
    assert read(client, task["id"])["kind"] is None
    assert len(runs_of(client, task["id"])) == 1

    assert unblock(client, loops["id"], task["id"]).is_success
    assert answered(client, run, "accept")["state"] == "completed"
    assert blockers_of(client, task) == [fine["number"], loops["number"]]


def test_a_kind_removed_meanwhile_adds_no_blocker(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    # A Project unlike cdeck: a book, with a Kind of its own and no Kind for bugs.
    project, task = suggesting(client, tmp_path, workflows)
    add_kinds(client, project["id"], translate="Into another language.")
    first = make_task(client, project["id"], "Glossary")
    says(claude, said("blocked", first["number"], kind="translate"))
    run = triage(client, task)
    kinds = [k for k in project_of(client, project["id"])["kinds"] if k["name"] != "translate"]
    assert client.patch(f"/api/projects/{project['id']}", json={"kinds": kinds}).is_success

    refused = answer(client, run, "accept")

    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "assessment_value_removed"
    assert "the Kind translate" in refused.json()["message"]
    assert blockers_of(client, task) == []


# --- Refuse ---------------------------------------------------------------------------------


def test_refusing_adds_no_blocker_and_the_task_goes_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, _, run = waits_for_blocker(client, tmp_path, workflows, claude)

    run = answered(client, run, "refuse", note="It can start now.")

    assert run["state"] == "completed"
    assert run["suggestion"]["answer"] == "refuse"
    assert blockers_of(client, task) == []
    assert read(client, task["id"])["effort"] == "small"
    follow = get_run(client, run["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["approval"]) == ("small", None)
    assert follow["state"] != "queued"
    [carried] = [t for _, t in held_notes(client, follow["id"]) if "It can start now." in t]
    assert "Note at Gate cdeck:suggestion (refuse): It can start now." in carried


@pytest.mark.parametrize("text", ["accept", "refuse"])
@pytest.mark.parametrize("on", [False, True])
def test_the_approval_is_the_triage_runs_own(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    on: bool,
    text: str,
) -> None:
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "triage", SUGGESTING.replace("[mine]", f"[{project['name']}]"))
    minimal(workflows, "small", project["name"])
    assert pick(client, project["id"], triage="triage", small="small").is_success
    tracks = project_of(client, project["id"])["tracks"]
    switched = [t | {"start_when_taken_on": on} if t["name"] == "small" else t for t in tracks]
    assert client.patch(f"/api/projects/{project['id']}", json={"tracks": switched}).is_success
    first = make_task(client, project["id"], "First")
    task = waiting(client, project)
    says(claude, said("blocked", first["number"]))
    run = finished(client, taken(client, task["id"])["run"]["id"])
    assert run["state"] == "at_gate", run

    run = answered(client, run, text)

    assert blockers_of(client, task) == ([first["number"]] if text == "accept" else [])
    if on:
        follow = get_run(client, run["follow_on"]["run_id"])
        assert (follow["workflow_id"], follow["approval"]) == ("small", None)
        assert (follow["state"] == "queued") is (text == "accept")
    else:
        assert run["follow_on"] is None
        assert "Start when taken on is off" in run["track_note"]
        assert read(client, task["id"])["track_awaits_dispatch"] is True
