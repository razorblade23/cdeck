"""Your overruling of a review at a Gate (T-1162). A Project with no git repository, no GitHub and
no tests.
"""

from pathlib import Path

import pytest
import test_repeat_steps
from fastapi.testclient import TestClient
from run_helpers import finished, get_run, retry_run
from sqlmodel import Session
from test_finding_tasks import STUCK, made, ran, read, setup
from test_findings import agent, finding, gives, review
from test_repeat_steps import prompts, repeat, returns
from test_tasks import make_task

from cdeck.workflows import findings
from cdeck.workflows.models import Run

check = test_repeat_steps.check  # the fixture

ANSWERS = [
    {"answer": "wrong", "findings": "rejected"},
    {"answer": "defer", "findings": "deferred", "does": "Makes Tasks."},
    "stop",
]
GATE = {"id": "overrule", "type": "gate", "message": "Still blocked.", "answers": ANSWERS}
NO_NOTE = "You overruled it at the Gate, without a note."


def answer(client: TestClient, run: dict, text: str, note: str = "", marks=(), **headers):
    body = {
        "answer": text,
        "note": note,
        "findings": [{"step_key": s, "number": n, "state": state} for s, n, state in marks],
    }
    return client.post(f"/api/runs/{run['id']}/answer", json=body, headers=headers)


def states(run: dict) -> dict[tuple[str, int], tuple[str, str, bool]]:
    return {
        (one["step_key"], f["number"]): (f["state"], f["reason"], f["overruled"])
        for one in run["findings"]
        for f in one["findings"]
    }


def gate_output(run: dict) -> dict:
    [step] = [s for s in run["steps"] if s["type"] == "gate"]
    return step["output"]


# --- The file ---------------------------------------------------------------------------------


def test_a_gates_answer_may_say_what_it_does_to_findings(check) -> None:
    for version in (1, 2):
        assert check([review(), GATE], version)["usable"] is True


def test_another_value_of_findings_is_an_error(check) -> None:
    gate = GATE | {"answers": [{"answer": "wrong", "findings": "fixed"}]}

    entry = check([review(), gate])

    assert entry["usable"] is False
    assert "answers" in entry["unusable_reason"]


def test_findings_with_no_earlier_step_that_returns_a_list_is_an_error(check) -> None:
    entry = check([GATE, review()])

    assert entry["usable"] is False
    assert "no earlier step returns a list of findings" in entry["unusable_reason"]


# --- The Gate ---------------------------------------------------------------------------------


def test_the_gate_lists_every_open_blocking_finding_of_the_steps_before_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, origin = setup(client, tmp_path, workflows, [review(), review("pages"), GATE])
    returns(
        claude,
        gives(
            finding(1),
            finding(2, grade="tidy_up", basis="none"),
            finding(3, state="fixed"),
        ),
        gives(finding(1, title="The button is hidden")),
    )

    run = ran(client, origin)

    gate = run["gate"]["findings"]
    assert [(f["step_key"], f["number"], f["title"]) for f in gate["listed"]] == [
        ("review", 1, "Total is wrong"),
        ("pages", 1, "The button is hidden"),
    ]
    assert gate["listed"][0]["where"] == "lib/total.kt:7"
    assert gate["answers"] == [
        {"answer": "wrong", "state": "rejected"},
        {"answer": "defer", "state": "deferred"},
        {"answer": "stop", "state": None},
    ]


def test_a_mark_wins_over_the_answer_and_your_note_is_the_reason(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    after = agent("after", "Left: {{ review.findings }}")
    project, origin = setup(client, tmp_path, workflows, [review(), GATE, after])
    covering = make_task(client, project["id"], "Time zones")
    returns(
        claude,
        gives(
            finding(1, title="One"),
            finding(2, title="Two"),
            finding(3, title="Three", older=True),
            finding(4, title="Four", covered_by=f"T-{covering['number']}"),
        ),
        {},
    )
    run = ran(client, origin)

    response = answer(
        client, run, "wrong", "Not so.", [("review", n, "deferred") for n in (2, 3, 4)]
    )
    assert response.status_code == 200, response.text
    run = finished(client, run["id"])

    assert run["state"] == "completed", run
    assert gate_output(run) == {
        "answer": "wrong",
        "note": "Not so.",
        "findings": [
            {"step": "review", "number": 1, "state": "rejected"},
            {"step": "review", "number": 2, "state": "deferred"},
            {"step": "review", "number": 3, "state": "deferred"},
            {"step": "review", "number": 4, "state": "deferred"},
        ],
    }
    assert states(run) == {
        ("review", 1): ("rejected", "Not so.", True),
        ("review", 2): ("deferred", "Not so.", True),
        ("review", 3): ("deferred", "Not so.", True),
        ("review", 4): ("deferred", "Not so.", True),
    }
    assert "#1 blocking, rejected: One" in prompts(claude)[-1]
    two, three = sorted(
        made(client, project, origin, covering), key=lambda t: t["title"], reverse=True
    )
    assert (two["title"], three["title"]) == ("Two", "Three")
    task = read(client, two)
    assert (task["column"], task["parent_id"], task["kind"]) == ("intake", None, None)
    assert [(label["name"], label["origin"]) for label in task["labels"]] == [
        ("needs-triage", "cdeck")
    ]
    assert "Not so." in task["body"] and f"R-{run['id']}" in task["body"]
    assert [b["id"] for b in two["blocked_by"]] == [origin["id"]]
    assert three["blocked_by"] == []


def test_without_a_note_the_reason_says_that_you_overruled_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), GATE, STUCK])
    returns(claude, gives(finding()), {})
    run = ran(client, origin)

    assert answer(client, run, "defer").status_code == 200
    run = finished(client, run["id"])

    # A Failed Run makes the Task too, and a Retry makes no second one.
    assert run["state"] == "failed", run
    assert states(run) == {("review", 1): ("deferred", NO_NOTE, True)}
    [task] = made(client, project, origin)
    returns(claude, {"ok": True})
    assert retry_run(client, run["id"]).status_code == 200
    run = finished(client, run["id"])
    assert [t["id"] for t in made(client, project, origin)] == [task["id"]]
    assert states(run) == {("review", 1): ("deferred", NO_NOTE, True)}


def test_an_answer_without_findings_leaves_them_open_whatever_is_marked(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(claude, gives(finding()))
    run = ran(client, origin)

    assert answer(client, run, "stop", "Enough.", [("review", 1, "deferred")]).status_code == 200
    run = finished(client, run["id"])

    assert gate_output(run)["findings"] == [{"step": "review", "number": 1, "state": "open"}]
    assert states(run) == {("review", 1): ("open", "", False)}
    assert made(client, project, origin) == []


def test_a_mark_of_a_finding_the_gate_does_not_list_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(claude, gives(finding(1)))
    run = ran(client, origin)

    response = answer(client, run, "wrong", marks=[("review", 9, "deferred")])

    assert response.status_code == 422
    assert response.json()["reason"] == "finding_not_listed"
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_an_agent_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(claude, gives(finding()))
    run = ran(client, origin)

    response = answer(client, run, "wrong", **{"X-Cdeck-Author": "agent"})

    assert response.status_code == 403
    assert states(get_run(client, run["id"])) == {("review", 1): ("open", "", False)}


@pytest.mark.parametrize(
    "text, state, tasks", [("wrong", "rejected", []), ("defer", "deferred", ["Total is wrong"])]
)
def test_what_you_overruled_stays_so_when_a_later_pass_calls_it_open(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    text: str,
    state: str,
    tasks: list[str],
) -> None:
    loop = repeat(2, [review(), GATE])
    project, origin = setup(client, tmp_path, workflows, [loop])
    returns(
        claude,
        gives(finding(1)),
        gives(finding(1)),  # open again, so the Gate of Pass 2 is reached
    )
    run = ran(client, origin)
    assert answer(client, run, text, "Not now.").status_code == 200
    run = finished(client, run["id"])

    assert run["state"] == "at_gate", run
    assert states(run) == {("review", 1): (state, "Not now.", True)}
    assert run["gate"]["findings"]["listed"] == []

    assert answer(client, run, "stop").status_code == 200
    finished(client, run["id"])
    assert [t["title"] for t in made(client, project, origin)] == tasks


def test_a_clean_verdict_does_not_fail_for_an_open_finding_you_overruled(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, origin = setup(client, tmp_path, workflows, [repeat(2, [review(), GATE])])
    returns(claude, gives(finding(1)), gives(finding(1), verdict="clean"))
    run = ran(client, origin)
    assert answer(client, run, "defer").status_code == 200

    run = finished(client, run["id"])

    assert run["state"] == "completed", run
    assert states(run) == {("review", 1): ("deferred", NO_NOTE, True)}
    assert [t["title"] for t in made(client, project, origin)] == ["Total is wrong"]


def test_a_later_list_keeps_any_state_but_open_and_may_copy_what_you_deferred(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    loop = repeat(2, [review(), GATE])
    _, origin = setup(client, tmp_path, workflows, [loop])
    returns(
        claude,
        gives(finding(1), finding(2)),
        gives(finding(1, state="fixed"), finding(2, state="deferred", reason="As you said.")),
    )
    run = ran(client, origin)
    assert answer(client, run, "defer", "Later.").status_code == 200
    run = finished(client, run["id"])

    assert run["state"] == "at_gate", run
    assert states(run) == {
        ("review", 1): ("fixed", "", False),
        ("review", 2): ("deferred", "As you said.", True),
    }


def test_t1166_asks_which_blocking_findings_are_open_and_which_you_overruled(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, origin = setup(client, tmp_path, workflows, [review(), GATE])
    returns(
        claude,
        gives(finding(1), finding(2, state="fixed"), finding(3, grade="tidy_up", basis="none")),
    )
    run = ran(client, origin)

    def asked(key: str):
        with Session(client.app.state.engine) as db:
            return findings.blocking_of(db, db.get(Run, run["id"]), key)

    before = asked("review")
    assert ([f["number"] for f in before.open], before.overruled) == ([1], [])
    answer(client, run, "wrong")
    finished(client, run["id"])
    after = asked("review")
    assert (after.open, [f["number"] for f in after.overruled]) == ([], [1])
    assert after.step_id == before.step_id
    assert asked("other") is None


def test_a_gate_without_the_key_is_as_before(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    gate = GATE | {"answers": ["go", "stop"]}
    _, origin = setup(client, tmp_path, workflows, [review(), gate])
    returns(claude, gives(finding()))
    run = ran(client, origin)
    assert run["gate"]["findings"] is None

    assert answer(client, run, "go").status_code == 200
    run = finished(client, run["id"])

    assert gate_output(run) == {"answer": "go", "note": ""}
    assert states(run) == {("review", 1): ("open", "", False)}
