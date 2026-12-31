"""Each Track's switch **Start when taken on** (ADR-0082): whether the Approval a Take on gave
Triage carries over to the Workflow of the Track that Triage's Assessment gives.
"""

import json
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_push_sender import FakePushSender, the_message
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, retry_run
from stand_in_ollama import StandInOllama
from test_intake import read, runs_of, waiting
from test_local_track import MODEL_STEP, answers, ollama, triaging
from test_take_on import shown, taken
from test_tasks import make_task
from test_track_gate import answer
from test_track_run import track_run
from test_web_push import register
from track_helpers import pick, project_of, rule, set_track
from workflow_helpers import minimal, write_workflow
from worktree_helpers import switched_on

__all__ = ["ollama"]  # a fixture of `test_local_track`

# A Triage that asks at a Gate before it assesses, so that its Run has something to carry over.
ASKING = MODEL_STEP.replace(
    "steps:\n",
    "steps:\n  - id: ask\n    type: gate\n    message: Go?\n    answers: [go, no]\n",
)


@pytest.fixture
def project(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> dict:
    """A Project with a Track for each Effort, all with the switch off."""
    project = switched_on(client, git, tmp_path)
    write_triage(workflows, project, MODEL_STEP)
    for file_id in ("trivial", "small", "large"):
        minimal(workflows, file_id, project["name"])
    assert pick(
        client, project["id"], triage="triage", trivial="trivial", small="small", large="large"
    ).is_success
    return project


def write_triage(workflows: Path, project: dict, template: str, extra: str = "") -> None:
    text = template.format(backend="").replace("[mine]", f"[{project['name']}]")
    write_workflow(workflows, "triage", extra + text)


def says(claude: Path, track: str, **output: str) -> None:
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(),
            stand_in_claude.result(answers({"track": track, **output})),
        ],
    )


def switch(client: TestClient, project: dict, name: str, on: bool = True):
    tracks = project_of(client, project["id"])["tracks"]
    changed = [t | {"start_when_taken_on": on} if t["name"] == name else t for t in tracks]
    return client.patch(f"/api/projects/{project['id']}", json={"tracks": changed})


def switches(client: TestClient, project: dict) -> dict[str, bool]:
    tracks = project_of(client, project["id"])["tracks"]
    return {t["name"]: t["start_when_taken_on"] for t in tracks}


def take_on_and_triage(client: TestClient, task: dict) -> dict:
    return finished(client, taken(client, task["id"])["run"]["id"])


def waits_for_your_dispatch(client: TestClient, task: dict, ended: dict) -> None:
    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert "Start when taken on is off" in ended["track_note"]
    assert "▷ Run" in ended["track_note"]
    assert read(client, task["id"])["track_awaits_dispatch"] is True
    assert len(runs_of(client, task["id"])) == 1


def passes_on(client: TestClient, task: dict, ended: dict, workflow: str) -> None:
    assert ended["state"] == "completed"
    assert ended["track_note"] is None
    follow = get_run(client, ended["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["carried_from"]["run_id"]) == (workflow, ended["id"])
    assert read(client, task["id"])["track_awaits_dispatch"] is False


# --- The switch ----------------------------------------------------------------------------


def test_every_track_starts_with_the_switch_off_and_it_is_saved_with_the_list(
    client: TestClient, project: dict
) -> None:
    assert switches(client, project) == dict.fromkeys(
        ["human", "trivial", "small", "large", "default"], False
    )
    version = project_of(client, project["id"])["lists_version"]

    assert switch(client, project, "small").is_success

    assert switches(client, project)["small"] is True
    assert switches(client, project)["large"] is False
    assert project_of(client, project["id"])["lists_version"] != version
    assert switch(client, project, "small", on=False).is_success
    assert project_of(client, project["id"])["lists_version"] == version


def test_a_track_whose_workflow_is_human_never_has_the_switch(
    client: TestClient, project: dict
) -> None:
    tracks = project_of(client, project["id"])["tracks"]
    tracks.insert(1, rule("mine", "human", efforts=["large"]))
    on = [t | {"start_when_taken_on": True} for t in tracks]

    response = client.patch(f"/api/projects/{project['id']}", json={"tracks": on})

    assert response.status_code == 200, response.text
    assert switches(client, project) == {
        "human": False,
        "mine": False,
        "trivial": True,
        "small": True,
        "large": True,
        "default": False,
    }


# --- The Approval --------------------------------------------------------------------------


def test_with_the_switch_off_triage_begins_nothing_and_the_task_waits(
    client: TestClient, project: dict, workflows: Path, claude: Path
) -> None:
    write_triage(workflows, project, ASKING)
    says(claude, "small")
    task = waiting(client, project)
    held = finished(client, taken(client, task["id"])["run"]["id"])

    assert answer(client, held["id"], "go", note="Keep it short.").is_success
    ended = finished(client, held["id"])

    waits_for_your_dispatch(client, task, ended)
    assert read(client, task["id"])["track"] == "small"
    notes = client.get(f"/api/tasks/{task['id']}/notes").json()
    [carried] = [n for n in notes if n["author"] == "cdeck"]
    assert "Keep it short." in carried["text"]


def test_with_the_switch_on_the_approval_passes_on_once(
    client: TestClient, project: dict, claude: Path
) -> None:
    assert switch(client, project, "small").is_success
    says(claude, "small")
    task = waiting(client, project)

    ended = take_on_and_triage(client, task)

    passes_on(client, task, ended, "small")
    assert len(runs_of(client, task["id"])) == 2


def test_the_switch_of_the_track_the_assessment_gives_counts_as_it_is_then(
    client: TestClient, project: dict, workflows: Path, claude: Path
) -> None:
    write_triage(workflows, project, ASKING)
    says(claude, "large")
    task = waiting(client, project)
    held = finished(client, taken(client, task["id"])["run"]["id"])

    assert switch(client, project, "large").is_success  # while the Gate waits
    assert answer(client, held["id"], "go").is_success

    passes_on(client, task, finished(client, held["id"]), "large")


def test_a_local_backend_still_waits_with_the_switch_on(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    mine = triaging(client, tmp_path, workflows, ollama, local=True)
    project = project_of(client, mine["project_id"])
    assert switch(client, project, "small").is_success
    task = waiting(client, project)
    ollama.content = json.dumps(answers({"track": "small"}))

    ended = take_on_and_triage(client, task)

    assert ended["follow_on"] is None
    assert "local Backend" in ended["track_note"]
    assert read(client, task["id"])["track_awaits_dispatch"] is True


def test_a_human_track_only_notifies(
    client: TestClient, project: dict, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    assert pick(client, project["id"], large="human").is_success
    says(claude, "large")
    task = waiting(client, project)

    ended = take_on_and_triage(client, task)

    assert ended["follow_on"] is None and ended["track_note"] is None
    now = read(client, task["id"])
    assert "ready-for-human" in [label["name"] for label in now["labels"]]
    assert now["track_awaits_dispatch"] is False
    assert "Track" in the_message(push_sender)


@pytest.mark.parametrize("on", [True, False])
def test_a_task_with_an_assessment_starts_its_track_only_with_the_switch_on(
    client: TestClient, project: dict, on: bool
) -> None:
    assert switch(client, project, "small", on=on).is_success
    task = waiting(client, project)
    set_track(client, task["id"], "small")
    before = shown(client, task["id"])

    answered = taken(client, task["id"])

    assert read(client, task["id"])["column"] == "later"
    if on:
        assert before["workflow_id"] == "small"
        assert answered["run"]["workflow_id"] == "small"
        assert answered["no_run_reason"] is None
    else:
        assert before["workflow_id"] is None
        assert "Start when taken on is off for the small Track" in before["no_run_reason"]
        assert answered["run"] is None
        assert answered["no_run_reason"] == before["no_run_reason"]
        assert runs_of(client, task["id"]) == []


def test_a_retry_keeps_that_taking_the_task_on_approved_the_run(
    client: TestClient, project: dict, claude: Path
) -> None:
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result({"outcome": 1})]
    )
    task = waiting(client, project)
    failed = take_on_and_triage(client, task)
    assert failed["state"] == "failed"

    says(claude, "small")
    assert retry_run(client, failed["id"]).status_code == 200

    waits_for_your_dispatch(client, task, finished(client, failed["id"]))


# --- What does not look at the switch ------------------------------------------------------


def by_run(client: TestClient, project: dict, task: dict) -> None:
    assert track_run(client, task["id"]).status_code == 201


def by_dispatch(client: TestClient, project: dict, task: dict) -> None:
    dispatched(client, task["id"], "triage")


def by_run_next(client: TestClient, project: dict, task: dict) -> None:
    plan = client.get(f"/api/projects/{project['id']}/run-next").json()
    body = {"task_ids": [task["id"]], "digest": plan["digest"]}
    assert client.post(f"/api/projects/{project['id']}/run-next", json=body).is_success


def by_trigger(client: TestClient, project: dict, task: dict) -> None:
    added = client.post(f"/api/tasks/{task['id']}/labels", json={"name": "go"})
    assert added.is_success, added.text


@pytest.mark.parametrize("begin", [by_run, by_dispatch, by_run_next, by_trigger])
def test_work_you_asked_for_passes_approval_on_with_the_switch_off(
    client: TestClient, project: dict, workflows: Path, claude: Path, begin
) -> None:
    if begin is by_trigger:
        write_triage(workflows, project, MODEL_STEP, extra="trigger: {label: go}\n")
    says(claude, "small")
    task = make_task(client, project["id"], "mine", column="next")

    begin(client, project, task)
    [first] = runs_of(client, task["id"])[-1:]
    ended = finished(client, first["id"])

    passes_on(client, task, ended, "small")


def test_an_escalate_in_a_run_begun_by_taking_on_does_not_look_at_the_switch(
    client: TestClient, project: dict, workflows: Path, claude: Path
) -> None:
    write_triage(workflows, project, MODEL_STEP)
    assert switch(client, project, "small").is_success
    assert pick(client, project["id"], small="triage").is_success
    assert switch(client, project, "small").is_success
    says(claude, "large", outcome="escalate")
    task = waiting(client, project)
    set_track(client, task["id"], "small")
    held = finished(client, taken(client, task["id"])["run"]["id"])
    assert held["state"] == "at_gate"

    assert answer(client, held["id"], "go").is_success

    follow = get_run(client, get_run(client, held["id"])["follow_on"]["run_id"])
    assert follow["workflow_id"] == "large"
    assert read(client, task["id"])["track_awaits_dispatch"] is False
