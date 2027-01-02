"""Queued Runs start in the order the Queue shows: by Priority, then oldest first, across Projects.
A Run going straight on to its next Agent step may go ahead of those of its own Priority or lower,
and one that can't start holds up no other.

An older Queued Run beside a free place is had by lowering the cap to 0 while it is Dispatched, or
by a Session on its Task that then ends, and by not looking at the Runs after.
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, dispatched, finished, get_run, retry_run
from stand_in_ollama import StandInOllama
from test_asking import ASKS, answered
from test_blockers import block
from test_file_changing_steps import BUILD, LOOK, script, wait_until_called
from test_local_attempts import STEP as LABEL
from test_local_attempts import set_up as local_task
from test_plan_hold import CODEX_LOOK, codex_session, hold
from test_project_runs import project_runs
from test_projects import make_project
from test_start import started
from test_stopping_steps import TRIAGE_LOCAL, cancel
from test_tasks import make_task
from test_track_handover import TRIAGE
from test_track_run import track_run
from test_triggers import add, runs_of, synced_project, task_of
from track_helpers import add_kinds, assess, project_of, rule
from workflow_helpers import write_workflow
from worktree_helpers import switched_on

from cdeck.board.turns import project_turn

GATED = """\
version: 1
projects: [{projects}]
steps:
  - id: ask
    type: gate
    message: Go?
    answers: [go]
  - id: look
    type: agent
    changes_files: false
    prompt: Look.
"""

LOOK_THEN_GATED = LOOK.replace("id: build", "id: first") + GATED.split("steps:\n")[1]

NOTIFIED_FIRST = """\
version: 1
projects: [{projects}]
steps:
  - id: note
    type: notify
    message: Beginning.
  - id: look
    type: agent
    changes_files: false
    prompt: Look.
"""

TWO_LOOKS_NOTIFIED_BETWEEN = (
    LOOK
    + """\
  - id: note
    type: notify
    message: Half way.
  - id: again
    type: agent
    changes_files: false
    prompt: More.
"""
)


def limit(client: TestClient, cap: int) -> None:
    client.app.state.runs._agent_step_limit = cap
    client.app.state.runs._read_only_step_limit = cap  # these Runs' steps are read-only


def ceiling(client: TestClient, places: int | None) -> None:
    client.app.state.runs._agent_step_ceiling = places


def cap_of(workflow_id: str) -> str:
    """What a Run of the Workflow waits for when its Project's limit is full: the Agent step
    limit for `build`, the Read-only step limit for the read-only Workflows here.
    """
    return "cap" if workflow_id == "build" else "read_only_cap"


def queued_behind_no_place(client: TestClient, task_id: int, workflow_id: str = "look") -> dict:
    """A Run Dispatched while the cap had no room, which has room from now on."""
    limit(client, 0)
    run = dispatched(client, task_id, workflow_id)
    limit(client, 1)
    assert (run["state"], run["queued_for"]) == ("queued", cap_of(workflow_id))
    return run


def two_projects(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[dict, dict]:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    mine = make_project(client, tmp_path / "a", "mine")
    other = make_project(client, tmp_path / "b", "other")
    write_workflow(workflows, "look", LOOK, projects="mine, other")
    return mine, other


def state_of(client: TestClient, run: dict) -> tuple[str, str | None]:
    found = get_run(client, run["id"])
    return found["state"], found["queued_for"]


def assert_waits_behind(
    client: TestClient, newer: dict, older: dict, *, then: str | None = None
) -> None:
    """The newer Run has not taken the free place, and the next look gives it to the older. The
    newer then waits for `then`: the limit of its own Project, or the ceiling across Projects.
    """
    own = cap_of(newer["workflow_id"])
    assert state_of(client, newer) == ("queued", own)
    assert get_run(client, older["id"])["state"] == "queued"
    client.app.state.runs.look()
    assert get_run(client, older["id"])["state"] == "running"
    assert state_of(client, newer) == ("queued", then or own)


def test_a_newly_dispatched_run_does_not_pass_an_older_queued_one_it_competes_with_for_the_ceiling(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    ceiling(client, 1)  # one place across both Projects, which the two compete for
    gate = script(claude, tmp_path, held=True)
    older = queued_behind_no_place(client, make_task(client, other["id"])["id"])

    newer = dispatched(client, make_task(client, mine["id"])["id"], "look")

    [listed] = project_runs(client, mine["id"])
    assert (listed["queue_position"], listed["queued_for"]) == (1, "read_only_cap")
    assert_waits_behind(client, newer, older, then="ceiling")
    gate.touch()
    assert finished(client, older["id"])["state"] == "completed"
    assert finished(client, newer["id"])["state"] == "completed"


def test_a_run_a_trigger_begins_does_not_pass_an_older_queued_one(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_workflow(workflows, "look", LOOK, projects="mine")
    triggered_look = LOOK.replace("steps:", "trigger: {{label: go}}\nsteps:")
    write_workflow(workflows, "go", triggered_look, projects="mine")
    script(claude, tmp_path, held=True)
    older = queued_behind_no_place(client, make_task(client, project["id"])["id"])

    add(client, task_of(client, project, 1)["id"], "go")

    [newer] = [r for r in runs_of(client, project) if r["id"] != older["id"]]
    assert newer["trigger_label"] == "go"
    assert_waits_behind(client, newer, older)


def test_an_answered_gate_does_not_pass_an_older_queued_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    write_workflow(workflows, "gated", GATED, projects="mine")
    script(claude, tmp_path, held=True)
    older = queued_behind_no_place(client, make_task(client, project["id"], "older")["id"])
    newer = dispatched(client, make_task(client, project["id"], "newer")["id"], "gated")

    response = client.post(f"/api/runs/{newer['id']}/answer", json={"answer": "go"})

    assert response.status_code == 200, response.text
    assert_waits_behind(client, newer, older)


def held_by_a_session(client: TestClient, task: dict) -> dict:
    """A Run Queued only because its Task has a Session."""
    started(client, task["id"])
    run = dispatched(client, task["id"], "look")
    assert (run["state"], run["queued_for"]) == ("queued", "session")
    return run


def test_answered_questions_do_not_pass_an_older_queued_run(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    ceiling(client, 1)  # one place across both Projects, which the two compete for
    write_workflow(workflows, "triage", ASKS, projects="mine")
    blocked = make_task(client, other["id"])
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    older = held_by_a_session(client, blocked)
    newer = dispatched(client, make_task(client, mine["id"])["id"], "triage")
    newer = finished(client, newer["id"])
    assert newer["state"] == "asking"
    session_host.end(blocked["id"])
    script(claude, tmp_path, held=True)

    response = client.post(
        f"/api/runs/{newer['id']}/asking",
        json={"attempt_id": newer["asking"]["attempt_id"], "choice": "answer", "text": "2."},
    )

    assert response.status_code == 200, response.text
    assert_waits_behind(client, newer, older, then="ceiling")


def test_a_retried_run_does_not_pass_an_older_queued_one(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    ceiling(client, 1)  # one place across both Projects, which the two compete for
    blocked = make_task(client, other["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], exit_code=1)
    older = held_by_a_session(client, blocked)
    newer = dispatched(client, make_task(client, mine["id"])["id"], "look")
    assert finished(client, newer["id"])["state"] == "failed"
    session_host.end(blocked["id"])
    script(claude, tmp_path, held=True)

    response = retry_run(client, newer["id"], {})

    assert response.status_code == 200, response.text
    assert_waits_behind(client, newer, older, then="ceiling")


def test_an_older_run_answered_goes_ahead_of_a_newer_queued_one(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", ASKS, projects="mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    older = dispatched(client, make_task(client, project["id"], "older")["id"], "triage")
    older = finished(client, older["id"])
    newer = queued_behind_no_place(client, make_task(client, project["id"], "newer")["id"])
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(),
            stand_in_claude.result({"outcome": "ready_for_agent", "comment": "Fine."}),
        ],
    )

    assert answered(client, older, "2.")["state"] == "completed"
    assert finished(client, newer["id"])["state"] == "completed"


@pytest.mark.parametrize(
    "workflow", [TWO_LOOKS_NOTIFIED_BETWEEN, LOOK_THEN_GATED], ids=["on", "gate"]
)
def test_only_a_run_going_straight_on_to_its_next_agent_step_goes_ahead_of_an_older_one(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    workflow: str,
) -> None:
    """With a Gate between, the Run is Answered, which is not going straight on."""
    mine, other = two_projects(client, tmp_path, workflows)
    ceiling(client, 1)  # one place across both Projects, which the two compete for
    write_workflow(workflows, "two", workflow, projects="mine")
    blocked = make_task(client, other["id"])
    gate = script(claude, tmp_path, held=True)
    older = held_by_a_session(client, blocked)
    newer = dispatched(client, make_task(client, mine["id"])["id"], "two")
    assert newer["state"] == "running"
    wait_until_called(claude)
    session_host.end(blocked["id"])
    gate.touch()

    done = finished(client, newer["id"])

    if done["state"] == "at_gate":
        response = client.post(f"/api/runs/{newer['id']}/answer", json={"answer": "go"})
        assert response.json()["queued_for"] == "read_only_cap", response.text
    else:
        assert done["state"] == "completed"
        # The older Run was looked at first in each look, and the place was never free for it.
        assert get_run(client, older["id"])["steps"][0]["attempts"] == []
    assert finished(client, older["id"])["state"] == "completed"


def test_a_new_run_that_begins_with_another_step_does_not_pass_either(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    write_workflow(workflows, "noted", NOTIFIED_FIRST, projects="mine")
    script(claude, tmp_path, held=True)
    older = queued_behind_no_place(client, make_task(client, project["id"], "a")["id"])

    newer = dispatched(client, make_task(client, project["id"], "b")["id"], "noted")

    assert_waits_behind(client, newer, older)


@pytest.mark.parametrize("held_by", ["session", "stopping"])
def test_an_older_queued_run_that_cannot_start_does_not_hold_the_others(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, held_by: str
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    write_workflow(workflows, "triage", LOOK, projects="other")
    blocked = make_task(client, other["id"])
    if held_by == "session":
        script(claude, tmp_path, held=True)
        older = held_by_a_session(client, blocked)
    else:
        stopping = cancel(client, claude, tmp_path, blocked["id"])
        script(claude, tmp_path, held=True)
        limit(client, 2)  # the cancelled step keeps its place
        older = dispatched(client, blocked["id"], "look")
    assert state_of(client, older) == ("queued", held_by)

    newer = dispatched(client, make_task(client, mine["id"])["id"], "look")

    assert newer["state"] == "running"
    if held_by == "stopping":
        stopping.stop()


def test_an_older_run_whose_worktree_cannot_be_made_yet_does_not_hold_the_others(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    (tmp_path / "other").mkdir()
    project = switched_on(client, git, tmp_path)
    other = make_project(client, tmp_path / "other", "other")
    write_workflow(workflows, "build", BUILD, projects=project["name"])
    write_workflow(workflows, "look", LOOK, projects="other")
    script(claude, tmp_path, held=True)
    older = queued_behind_no_place(client, make_task(client, project["id"])["id"], "build")
    newer = make_task(client, other["id"])

    with project_turn(project["id"], wait=False):  # as while a Session is being opened
        assert dispatched(client, newer["id"], "look")["state"] == "running"

    assert get_run(client, older["id"])["state"] == "queued"


def test_an_older_run_waiting_for_its_worktree_to_be_made_is_not_passed(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "build", BUILD, projects=project["name"])
    script(claude, tmp_path, held=True)
    older = queued_behind_no_place(client, make_task(client, project["id"], "a")["id"], "build")

    newer = dispatched(client, make_task(client, project["id"], "b")["id"], "build")

    assert_waits_behind(client, newer, older)


# A Run leaves as many free places as there are Runs ahead that compete for them.


@pytest.mark.parametrize(("places", "state"), [(2, "queued"), (3, "running")])
@pytest.mark.parametrize("shared", ["limit", "ceiling"])
def test_a_run_leaves_a_free_place_for_each_older_one_that_could_use_it(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    shared: str,
    places: int,
    state: str,
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    of = mine if shared == "limit" else other
    script(claude, tmp_path, held=True)
    older = [queued_behind_no_place(client, make_task(client, of["id"], t)["id"]) for t in "ab"]
    limit(client, places if shared == "limit" else 5)
    ceiling(client, places if shared == "ceiling" else None)

    newer = dispatched(client, make_task(client, mine["id"], "c")["id"], "look")

    assert newer["state"] == state
    client.app.state.runs.look()
    assert [get_run(client, run["id"])["state"] for run in older] == ["running", "running"]
    assert get_run(client, newer["id"])["state"] == state


@pytest.mark.parametrize(("places", "state"), [(2, "queued"), (3, "running")])
def test_a_local_step_leaves_a_free_place_for_each_older_one_that_could_use_it(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    ollama: StandInOllama,
    places: int,
    state: str,
) -> None:
    first = local_task(client, tmp_path, workflows, ollama)
    assert "backend: local" in LABEL  # what makes these compete for the local limit
    tasks = [first, make_task(client, first["project_id"], "b")]
    ollama.hang = True
    # One holds the only place while the older two are Dispatched.
    holding = dispatched(client, make_task(client, first["project_id"], "a")["id"], "label")
    older = [dispatched(client, task["id"], "label") for task in tasks]
    assert [run["state"] for run in older] == ["queued", "queued"]
    cap = client.put("/api/backends/local-cap", json={"cap": places + 1})
    assert cap.status_code == 204

    newer = dispatched(client, make_task(client, first["project_id"], "c")["id"], "label")

    assert newer["state"] == state
    ollama.hang = False
    ollama.release()
    for run in (holding, *older, newer):
        assert finished(client, run["id"])["state"] == "completed"


def test_of_two_places_an_older_run_that_cannot_start_takes_none(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    script(claude, tmp_path, held=True)
    held_by_a_session(client, make_task(client, project["id"], "a"))
    queued_behind_no_place(client, make_task(client, project["id"], "b")["id"])
    limit(client, 2)

    newer = dispatched(client, make_task(client, project["id"], "c")["id"], "look")

    assert newer["state"] == "running"


def test_older_runs_take_no_more_places_than_their_own_projects_limit_has(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    script(claude, tmp_path, held=True)
    for title in "ab":
        queued_behind_no_place(client, make_task(client, other["id"], title)["id"])
    ceiling(client, 2)  # the other Project, under a limit of one, can use only one of them

    newer = dispatched(client, make_task(client, mine["id"])["id"], "look")

    assert newer["state"] == "running"


# The Agent step limit counts each Project alone; the optional ceiling counts them all.


def test_runs_in_two_projects_run_at_once_under_a_limit_of_one(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    gate = script(claude, tmp_path, held=True)

    first = dispatched(client, make_task(client, mine["id"])["id"], "look")
    second = dispatched(client, make_task(client, other["id"])["id"], "look")

    assert (first["state"], second["state"]) == ("running", "running")
    gate.touch()
    assert finished(client, first["id"])["state"] == "completed"
    assert finished(client, second["id"])["state"] == "completed"


def test_two_steps_in_one_project_still_wait_for_the_limit(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    limit(client, 1)  # the Read-only step limit is 3 by default
    gate = script(claude, tmp_path, held=True)

    first = dispatched(client, make_task(client, project["id"], "a")["id"], "look")
    second = dispatched(client, make_task(client, project["id"], "b")["id"], "look")

    assert (first["state"], second["state"], second["queued_for"]) == (
        "running",
        "queued",
        "read_only_cap",
    )
    gate.touch()
    assert finished(client, first["id"])["state"] == "completed"
    assert finished(client, second["id"])["state"] == "completed"


def test_the_ceiling_holds_steps_across_projects_and_says_so(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    ceiling(client, 1)
    gate = script(claude, tmp_path, held=True)

    first = dispatched(client, make_task(client, mine["id"])["id"], "look")
    second = dispatched(client, make_task(client, other["id"])["id"], "look")

    assert first["state"] == "running"
    assert (second["state"], second["queued_for"]) == ("queued", "ceiling")
    [listed] = project_runs(client, other["id"])
    assert (listed["queue_position"], listed["queued_for"]) == (1, "ceiling")
    gate.touch()
    assert finished(client, first["id"])["state"] == "completed"
    assert finished(client, second["id"])["state"] == "completed"


def test_a_ceiling_below_the_limit_is_the_one_that_holds(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    limit(client, 3)
    ceiling(client, 1)
    script(claude, tmp_path, held=True)

    dispatched(client, make_task(client, project["id"], "a")["id"], "look")
    second = dispatched(client, make_task(client, project["id"], "b")["id"], "look")

    assert (second["state"], second["queued_for"]) == ("queued", "ceiling")


def test_an_older_queued_run_of_another_project_does_not_hold_back_a_newer_one(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    script(claude, tmp_path, held=True)
    older = queued_behind_no_place(client, make_task(client, other["id"])["id"])

    newer = dispatched(client, make_task(client, mine["id"])["id"], "look")

    assert newer["state"] == "running"
    assert get_run(client, older["id"])["state"] == "queued"


def test_an_older_queued_run_of_another_project_holds_back_a_newer_one_the_ceiling_cannot_fit(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    (tmp_path / "c").mkdir()
    third = make_project(client, tmp_path / "c", "third")
    write_workflow(workflows, "look", LOOK, projects="mine, other, third")
    ceiling(client, 2)
    script(claude, tmp_path, held=True)
    running = dispatched(client, make_task(client, mine["id"])["id"], "look")
    older = queued_behind_no_place(client, make_task(client, other["id"])["id"])
    assert running["state"] == "running"

    newer = dispatched(client, make_task(client, third["id"])["id"], "look")

    # One place is left under the ceiling, and the older Run has it by age.
    assert (newer["state"], newer["queued_for"]) == ("queued", "read_only_cap")
    assert get_run(client, older["id"])["state"] == "queued"


def test_a_stopping_step_counts_only_in_its_own_project(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="other")
    limit(client, 1)
    stopping = cancel(client, claude, tmp_path, make_task(client, other["id"], "gone")["id"])
    script(claude, tmp_path, held=True)

    same = dispatched(client, make_task(client, other["id"], "same")["id"], "look")
    elsewhere = dispatched(client, make_task(client, mine["id"])["id"], "look")

    assert (same["state"], same["queued_for"]) == ("queued", "read_only_cap")
    assert elsewhere["state"] == "running"
    stopping.stop()


# A free place goes to the highest Priority that can use it, and to the oldest within one
# (ADR-0087). A Task has its Track's, and an untriaged one is Normal. The Project here sorts
# its work by Kinds and Tracks of its own.

# The Kind of work each Track takes, and its Priority.
TRACKS = {
    "hotline": ("recall", "urgent"),
    "bench": ("repair", "high"),
    "counter": ("order", "normal"),
    "print-shop": ("leaflet", "low"),
}


def ranked(client: TestClient, project_id: int, **changed: str) -> None:
    """Give the Project the Tracks above, with `changed` Priorities where named."""
    if "recall" not in [kind["name"] for kind in project_of(client, project_id)["kinds"]]:
        add_kinds(client, project_id, **{kind: kind for kind, _ in TRACKS.values()})
    rules = {r["name"]: r for r in project_of(client, project_id)["tracks"]}
    added = [
        rule(track, "human", kinds=[kind], priority=changed.get(track.replace("-", "_"), level))
        for track, (kind, level) in TRACKS.items()
    ]
    response = client.patch(
        f"/api/projects/{project_id}", json={"tracks": [rules["human"], *added, rules["default"]]}
    )
    assert response.status_code == 200, response.text


def task_of_kind(client: TestClient, project_id: int, kind: str | None) -> int:
    """A new Task assessed as `kind`, or untriaged with none."""
    task_id = make_task(client, project_id, kind or "untriaged")["id"]
    if kind is not None:
        response = assess(client, task_id, kind)
        assert response.status_code == 200, response.text
    return task_id


def queued_runs(client: TestClient, project_id: int, *kinds: str | None) -> list[dict]:
    """A Queued Run for a Task of each Kind, Dispatched in this order."""
    return [queued_behind_no_place(client, task_of_kind(client, project_id, k)) for k in kinds]


def queue_of(client: TestClient, project_id: int) -> list[int]:
    """The ids of the Queued Runs, in the order the Project lists them."""
    listed = [r for r in project_runs(client, project_id) if r["state"] == "queued"]
    assert [r["queue_position"] for r in listed] == list(range(1, len(listed) + 1))
    return [r["run_id"] for r in listed]


def started_order(client: TestClient, runs: list[dict]) -> list[int]:
    """Let them all run, one at a time, and give their ids in the order they started."""
    ended = [finished(client, run["id"]) for run in runs]
    ended.sort(key=lambda run: run["steps"][0]["attempts"][0]["started_at"])
    return [run["id"] for run in ended]


def ranked_project(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    ranked(client, project["id"])
    return project


def test_a_free_place_goes_to_the_highest_priority_and_to_the_oldest_within_one(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = ranked_project(client, tmp_path, workflows)
    script(claude, tmp_path)
    low, normal, high, untriaged, second_high, urgent = queued_runs(
        client, project["id"], "leaflet", "order", "repair", None, "repair", "recall"
    )
    expected = [r["id"] for r in (urgent, high, second_high, normal, untriaged, low)]

    assert queue_of(client, project["id"]) == expected
    assert started_order(client, [low, normal, high, untriaged, second_high, urgent]) == expected


@pytest.mark.parametrize("held_by", ["session", "blocker", "plan_limit"])
def test_a_higher_run_that_cannot_start_holds_back_no_lower_one(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    held_by: str,
) -> None:
    project = ranked_project(client, tmp_path, workflows)
    script(claude, tmp_path, held=True)
    high = task_of_kind(client, project["id"], "repair")
    workflow = "look"
    if held_by == "session":
        started(client, high)
    elif held_by == "blocker":
        blocker = make_task(client, project["id"], "first")
        assert block(client, high, blocker["id"]).status_code == 200
    else:
        write_workflow(workflows, "on-codex", CODEX_LOOK, projects="mine")
        workflow = "on-codex"
        codex_session(client, session_host, project, five=99)
        hold(client, 80)
    waiting = dispatched(client, high, workflow)
    expected = "task_blocked" if held_by == "blocker" else held_by
    assert (waiting["state"], waiting["queued_for"]) == ("queued", expected)

    lower = dispatched(client, task_of_kind(client, project["id"], "order"), "look")

    assert lower["state"] == "running"


def test_a_changed_track_priority_reorders_runs_already_queued(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = ranked_project(client, tmp_path, workflows)
    script(claude, tmp_path)
    first, second = queued_runs(client, project["id"], "order", "leaflet")
    assert queue_of(client, project["id"]) == [first["id"], second["id"]]

    ranked(client, project["id"], print_shop="urgent")

    assert queue_of(client, project["id"]) == [second["id"], first["id"]]
    assert started_order(client, [first, second]) == [second["id"], first["id"]]


def test_the_follow_on_run_of_a_triage_that_gives_a_high_track_goes_ahead_of_older_runs(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = ranked_project(client, tmp_path, workflows)
    write_workflow(workflows, "triage", TRIAGE)
    write_workflow(workflows, "mend", LOOK, projects="mine")
    rules = project_of(client, project["id"])["tracks"]
    rules[2]["workflow"] = "mend"  # bench, which is High
    body = {"tracks": rules, "triage_workflow": "triage"}
    assert client.patch(f"/api/projects/{project['id']}", json=body).status_code == 200
    limit(client, 1)
    gate = tmp_path / "release"
    output = {"outcome": "routed", "kind": "repair", "effort": "small", "areas": [], "why": "."}
    stand_in_claude.script(
        claude,
        wait_for=str(gate),
        lines=[stand_in_claude.init(), stand_in_claude.result(output)],
    )
    triage = track_run(client, task_of_kind(client, project["id"], None))
    assert triage.status_code == 201, triage.text
    wait_until_called(claude)
    older = dispatched(client, task_of_kind(client, project["id"], "order"), "look")
    assert older["state"] == "queued"
    gate.touch()

    ended = finished(client, triage.json()["id"])

    follow = get_run(client, ended["follow_on"]["run_id"])
    assert follow["workflow_id"] == "mend"
    assert follow["state"] != "queued"
    assert get_run(client, older["id"])["steps"][0]["attempts"] == []


@pytest.mark.parametrize("shared", [True, False], ids=["ceiling", "no-ceiling"])
def test_priorities_are_compared_across_projects_only_where_they_share_a_limit(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, shared: bool
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    ranked(client, mine["id"])
    ceiling(client, 1 if shared else None)
    script(claude, tmp_path, held=True)
    normal = queued_behind_no_place(client, task_of_kind(client, other["id"], None))

    high = dispatched(client, task_of_kind(client, mine["id"], "repair"), "look")
    low = dispatched(client, task_of_kind(client, mine["id"], "leaflet"), "look")

    # The higher one passes an older Run of the other Project; the lower one of its own Project
    # waits for its own limit either way.
    assert high["state"] == "running"
    assert low["state"] == "queued"
    client.app.state.runs.look()
    assert get_run(client, normal["id"])["state"] == ("queued" if shared else "running")


def test_a_higher_run_of_another_project_holds_back_no_lower_one_without_a_shared_limit(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, other = two_projects(client, tmp_path, workflows)
    ranked(client, other["id"])
    script(claude, tmp_path, held=True)
    higher = queued_behind_no_place(client, task_of_kind(client, other["id"], "recall"))

    newer = dispatched(client, task_of_kind(client, mine["id"], None), "look")

    assert newer["state"] == "running"
    assert get_run(client, higher["id"])["state"] == "queued"


def test_a_higher_local_step_takes_the_local_place_first(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    first = local_task(client, tmp_path, workflows, ollama)
    ranked(client, first["project_id"])
    ollama.hang = True
    holding = dispatched(client, make_task(client, first["project_id"], "a")["id"], "label")
    normal = dispatched(client, first["id"], "label")
    high = dispatched(client, task_of_kind(client, first["project_id"], "repair"), "label")
    assert [normal["state"], high["state"]] == ["queued", "queued"]
    ollama.hang = False
    ollama.release()
    finished(client, holding["id"])

    assert started_order(client, [normal, high]) == [high["id"], normal["id"]]


@pytest.mark.parametrize(("places", "state"), [(2, "queued"), (3, "running")])
def test_a_lower_run_leaves_a_free_place_for_each_higher_one_newer_or_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, places: int, state: str
) -> None:
    project = ranked_project(client, tmp_path, workflows)
    script(claude, tmp_path, held=True)
    queued_runs(client, project["id"], "repair", "recall")
    limit(client, places)

    lower = dispatched(client, task_of_kind(client, project["id"], "order"), "look")

    assert lower["state"] == state


TWO_LOOKS = (
    LOOK
    + """\
    output:
      type: object
      required: [comment]
      properties:
        comment:
          type: string
  - id: again
    type: agent
    changes_files: false
    prompt: "Again, after: {{{{ build.comment }}}}"
"""
)


def steps_begun(client: TestClient, **runs: dict) -> list[str]:
    """Let the Runs end, and name their Attempts in the order they began, as `run/step`."""
    begun = []
    for name, run in runs.items():
        for step in finished(client, run["id"])["steps"]:
            begun += [(a["started_at"], f"{name}/{step['key']}") for a in step["attempts"]]
    return [what for _, what in sorted(begun)]


@pytest.mark.parametrize("age", ["older", "newer"])
@pytest.mark.parametrize(
    ("other", "gives_way"), [("repair", True), ("order", False), ("leaflet", False)]
)
def test_between_two_steps_a_run_gives_way_only_to_a_run_of_higher_priority(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    other: str,
    gives_way: bool,
    age: str,
) -> None:
    project = ranked_project(client, tmp_path, workflows)
    write_workflow(workflows, "two", TWO_LOOKS, projects="mine")
    limit(client, 1)
    gate = script(claude, tmp_path, held=True)
    waiting_task = task_of_kind(client, project["id"], other)
    if age == "older":
        waiting = held_by_a_session(client, {"id": waiting_task})
    normal = dispatched(client, task_of_kind(client, project["id"], "order"), "two")
    wait_until_called(claude)
    if age == "newer":
        waiting = dispatched(client, waiting_task, "look")
    else:
        session_host.end(waiting_task)

    client.app.state.runs.look()

    # The running step is left alone, whatever waits.
    assert state_of(client, normal) == ("running", None)
    assert get_run(client, waiting["id"])["state"] == "queued"
    gate.touch()

    begun = steps_begun(client, normal=normal, waiting=waiting)

    if gives_way:
        assert begun == ["normal/build", "waiting/build", "normal/again"]
    else:
        assert begun == ["normal/build", "normal/again", "waiting/build"]


BUILD_THEN_TELL = (
    BUILD
    + """\
    output:
      type: object
      required: [comment]
      properties:
        comment:
          type: string
  - id: again
    type: agent
    prompt: "Again, after: {{{{ build.comment }}}}"
"""
)


def held_from_now_on(claude: Path, tmp_path: Path) -> Path:
    """Agents that start from now on end only once the returned gate exists."""
    gate = tmp_path / "later"
    stand_in_claude.script(
        claude,
        wait_for=str(gate),
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
    )
    return gate


def until_first_step_ends(client: TestClient, run: dict) -> dict:
    """The Run as it is after the look that ended its first Step."""
    deadline = time.monotonic() + 30
    while get_run(client, run["id"])["steps"][0]["state"] == "running":
        client.app.state.runs.look()
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return get_run(client, run["id"])


def test_a_run_that_gave_way_waits_for_a_place_and_keeps_its_worktree_and_output(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    ranked(client, project["id"])
    write_workflow(workflows, "two", BUILD_THEN_TELL, projects=project["name"])
    write_workflow(workflows, "build", BUILD, projects=project["name"])
    gate = script(claude, tmp_path, held=True)
    task = task_of_kind(client, project["id"], "order")
    normal = dispatched(client, task, "two")
    wait_until_called(claude)
    worktree = client.get(f"/api/tasks/{task}").json()["worktree_path"]
    high = dispatched(client, task_of_kind(client, project["id"], "repair"), "build")
    held = held_from_now_on(claude, tmp_path)  # so that the higher Run keeps the place
    gate.touch()

    until_first_step_ends(client, normal)
    client.app.state.runs.look()

    assert state_of(client, high) == ("running", None)
    assert state_of(client, normal) == ("queued", "cap")
    assert queue_of(client, project["id"]) == [normal["id"]]
    held.touch()

    assert finished(client, normal["id"])["state"] == "completed"
    again = stand_in_claude.calls(claude)[-1]
    assert f"Again, after: {GOOD_OUTPUT['comment']}" in again["stdin"]
    assert again["cwd"] == worktree


def test_a_higher_run_that_cannot_start_makes_no_run_give_way(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = ranked_project(client, tmp_path, workflows)
    write_workflow(workflows, "two", TWO_LOOKS, projects="mine")
    limit(client, 1)
    gate = script(claude, tmp_path, held=True)
    high = held_by_a_session(client, {"id": task_of_kind(client, project["id"], "repair")})
    normal = dispatched(client, task_of_kind(client, project["id"], "order"), "two")
    wait_until_called(claude)
    gate.touch()

    assert finished(client, normal["id"])["state"] == "completed"
    left = get_run(client, high["id"])
    assert (left["state"], left["steps"][0]["attempts"]) == ("queued", [])


@pytest.mark.parametrize(
    ("places", "gives_way"), [(None, False), (2, False), (1, True)], ids=["none", "room", "full"]
)
def test_a_higher_run_under_another_limit_counts_only_where_it_meets_the_ceiling(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    places: int | None,
    gives_way: bool,
) -> None:
    project = switched_on(client, git, tmp_path)
    ranked(client, project["id"])
    write_workflow(workflows, "two", BUILD_THEN_TELL, projects=project["name"])
    write_workflow(workflows, "look", LOOK, projects=project["name"])
    ceiling(client, places)
    gate = script(claude, tmp_path, held=True)
    normal = dispatched(client, task_of_kind(client, project["id"], "order"), "two")
    wait_until_called(claude)
    client.app.state.runs._read_only_step_limit = 0
    high = dispatched(client, task_of_kind(client, project["id"], "repair"), "look")
    client.app.state.runs._read_only_step_limit = 1
    assert high["state"] == "queued"
    held_from_now_on(claude, tmp_path)
    gate.touch()

    until_first_step_ends(client, normal)

    assert state_of(client, normal) == (("queued", "cap") if gives_way else ("running", None))
