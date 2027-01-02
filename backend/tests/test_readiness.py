# ruff: noqa: F811  (the `start` fixture is imported, and the tests take it by name)
"""What the Run page and the Merge dialog are told of whether a Run is ready to merge, and the Note
on what you merged past. A Project with a layout of its own and no tests of its own.
"""

import pytest
from fastapi.testclient import TestClient
from run_helpers import get_run
from test_combine_steps import ended
from test_findings import finding
from test_join_steps import settle
from test_merge_by_hand import came_of
from test_merge_verdict import (
    BUILT,
    CLEAN,
    HOLD,
    KEYS,
    PASSED,
    Ran,
    build,
    looked,
    merge,
    proves,
    standard,
    start,  # noqa: F401
)

from cdeck.workflows import merge_verdict
from cdeck.workflows.models import Run

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

BLOCKED = {"verdict": "fix", "list": [finding(1), finding(2, title="A name", grade="tidy_up")]}


def assessed(client: TestClient, ran: Ran) -> dict:
    response = client.get(f"/api/tasks/{ran.task['id']}/merge")
    assert response.status_code == 200, response.text
    return response.json()


def press(client: TestClient, ran: Ran):
    shown = assessed(client, ran)
    body = {"title": "The work", "body": "", "expected_head": shown["head"]}
    if not shown["local"]:
        body["method"] = shown["default_method"]
    pressed = client.post(f"/api/tasks/{ran.task['id']}/merge", json=body)
    response = came_of(client, ran.task["id"], pressed)
    assert response.status_code == 200, response.text
    return response.json()


def notes_of(client: TestClient, ran: Ran) -> list[dict]:
    found = client.get(f"/api/tasks/{ran.task['id']}/notes").json()
    return [n for n in found if n["author"] == "cdeck"]


def run_readiness(client: TestClient, ran: Ran) -> dict | None:
    response = client.get(f"/api/runs/{ran.run['id']}/readiness")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("repo", [True, False])
def test_a_ready_run_says_why_and_merging_it_adds_no_note(start, client, repo: bool) -> None:
    ran = start(standard(**KEYS), BUILT, CLEAN, PASSED, repo=repo, merge_without_you=False)
    ended(client, ran.run["id"])

    found = assessed(client, ran)["readiness"]

    assert (found["ready"], found["reason"], found["moved"]) == (True, None, False)
    assert [(r["step"], r["value"]) for r in found["reviews"]] == [("look", "clean")]
    assert found["test"]["value"] == "passed"
    assert (found["verify"], found["commits_since_review"]) == ("none", [])
    assert run_readiness(client, ran) == found
    press(client, ran)
    assert notes_of(client, ran) == []


@pytest.mark.parametrize("repo", [True, False])
def test_merging_anyway_notes_what_was_merged_past_and_makes_no_task(
    start, client, repo: bool
) -> None:
    ran = start(standard(**KEYS), BUILT, BLOCKED, {"result": "failed"}, repo=repo,
                merge_without_you=False)  # fmt: skip
    ended(client, ran.run["id"])
    found = assessed(client, ran)["readiness"]
    assert (found["ready"], found["code"]) == (False, "merge_not_reviewed")
    assert "with 1 blocking finding still open." in found["reason"]
    assert [(f["step"], f["number"], f["overruled"]) for f in found["named"]] == [
        ("look", 1, False),
        ("look", 2, False),
    ]
    project = f"/api/projects/{ran.project['id']}/tasks"
    before = len(client.get(project).json())

    press(client, ran)

    [note] = notes_of(client, ran)
    assert note["text"].startswith("Merged anyway at ")
    assert (note["category"], note["superseded"]) == ("report", None)
    assert found["reason"] in note["text"]
    assert "- look #1: Total is wrong\n- look #2: A name" in note["text"]
    assert "`prove.result` did not show the commit as tested either." in note["text"]
    assert len(client.get(project).json()) == before


def test_a_refused_merge_adds_no_note(start, client) -> None:
    ran = start(standard(**KEYS), BUILT, BLOCKED, PASSED, merge_without_you=False)
    ended(client, ran.run["id"])
    ran.github.merge_failure = "A required check is missing."
    shown = assessed(client, ran)

    response = client.post(
        f"/api/tasks/{ran.task['id']}/merge",
        json={"title": "t", "method": "merge", "expected_head": shown["head"]},
    )

    response = came_of(client, ran.task["id"], response)
    assert response.status_code == 409, response.text
    assert notes_of(client, ran) == []


def test_a_commit_since_the_verdict_ends_it(start, client) -> None:
    ran = start(standard(**KEYS), BUILT, BLOCKED, PASSED, repo=False)
    ended(client, ran.run["id"])
    ran.git.commit(ran.worktree)

    found = assessed(client, ran)["readiness"]

    assert (found["ready"], found["reason"], found["moved"]) == (None, None, True)
    assert found["commits_since_verdict"] == 1
    assert len(found["commits_since_review"]) == 1
    assert found["reviews"][0]["value"] == "fix"
    press(client, ran)
    assert notes_of(client, ran) == []


def test_a_file_without_the_keys_is_told_that_it_names_neither(start, client) -> None:
    ran = start(standard(), BUILT, CLEAN, PASSED, repo=False)
    ended(client, ran.run["id"])

    found = assessed(client, ran)["readiness"]

    assert (found["ready"], found["names_review"], found["names_test"]) == (True, False, False)


def test_a_workflow_with_no_merge_step_shows_nothing_and_merges_as_before(start, client) -> None:
    ran = start([build()], BUILT, repo=False)
    ended(client, ran.run["id"])

    assert assessed(client, ran)["readiness"] is None
    assert run_readiness(client, ran) is None
    press(client, ran)
    assert notes_of(client, ran) == []


def test_an_unjudged_run_shows_what_is_known_and_nothing_that_never_ran(start, client) -> None:
    steps = [build(), looked(), proves(), HOLD, merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, PASSED, repo=False)
    settle(client, ran.run["id"], "at_gate")
    assert run_readiness(client, ran) is None  # still at work
    assert client.post(f"/api/runs/{ran.run['id']}/cancel").status_code in (200, 204)
    assert get_run(client, ran.run["id"])["merge_verdict"] is None

    found = run_readiness(client, ran)

    assert (found["ready"], found["moved"]) == (None, False)
    assert [r["value"] for r in found["reviews"]] == ["clean"]
    assert found["test"]["value"] == "passed"


def test_a_verdict_that_is_not_ready_without_words_is_given_those_of_its_code() -> None:
    run = Run(task_id=1, workflow_id="w", workflow_name="w", workflow={}, task_title="t")
    run.merge_verdict = {"ready": False, "code": "merge_conflict", "reason": None}

    assert merge_verdict.read(run).reason.startswith("The branch conflicts with the default")


def test_the_reason_counts_only_the_blocking_findings_still_open(start, client) -> None:
    said = {"verdict": "fix", "list": [finding(1), finding(2), finding(3, grade="tidy_up")]}
    ran = start(standard(**KEYS), BUILT, said, PASSED, repo=False)

    reason = ended(client, ran.run["id"])["merge_verdict"]["reason"]

    assert reason == "`look.verdict` is `fix`, with 2 blocking findings still open."


def test_a_merge_step_that_failed_and_has_no_commit_since_is_noted_when_merged(
    start, client
) -> None:
    ran = start(standard(**KEYS), BUILT, BLOCKED, PASSED)
    done = ended(client, ran.run["id"])
    assert done["state"] == "failed"

    press(client, ran)

    [note] = notes_of(client, ran)
    assert "with 1 blocking finding still open." in note["text"]
