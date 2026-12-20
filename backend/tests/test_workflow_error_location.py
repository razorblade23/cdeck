"""Where in a Workflow file its error is, as validating unsaved text tells."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from workflow_helpers import write_workflow

HEAD = "version: 1\nprojects: [web]\n"
STEPS = HEAD + "steps:\n"
GATE = "  - {id: ask, type: gate, message: Go, answers: [go, no]}\n"
AGENT = """\
  - id: triage
    type: agent
    output:
      type: object
      required: [outcome]
      properties:
        outcome: {type: string, enum: [a, a.b c]}
        free: {type: string}
"""


pytestmark = pytest.mark.usefixtures("web_project")


def validate(client: TestClient, workflows: Path, text: str, file_id: str = "flow") -> dict:
    write_workflow(workflows, file_id, "")
    response = client.post(f"/api/workflow-files/{file_id}/validate", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


def branched(inner: str, otherwise: str = "{id: o, type: notify, message: Hi}") -> str:
    """The Agent step, then a Condition with `inner` in its second case, whose name has a dot."""
    return (
        STEPS
        + AGENT
        + "  - id: c\n    type: condition\n    value: triage.outcome\n    cases:\n"
        + "      a: []\n"
        + "      a.b c:\n"
        + f"        - {inner}\n"
        + "    otherwise:\n"
        + f"      - {otherwise}\n"
    )


def at(step: list | None, *field: str | int) -> dict:
    return {"step": step, "field": list(field)}


@pytest.mark.parametrize(
    ("text", "location"),
    [
        # By the schema.
        (STEPS + GATE + "  - {id: n, type: notify, message: 5}\n", at([1], "message")),
        (STEPS + "  - {id: n, type: notify}\n", at([0], "message")),
        (STEPS + "  - {id: a, type: issue}\n", at([0], "comment")),
        (STEPS + "  - {id: a, type: issue, add: [x], comment: Hi}\n", at([0], "add")),
        (STEPS + "  - {id: a, type: notify, message: Hi, oops: 1}\n", at([0])),
        (STEPS + "  - {id: a, type: agent, limits: {turns: 0}}\n", at([0], "limits", "turns")),
        (branched("{id: n, type: notify, message: 5}"), at([1, 1, 0], "message")),
        (
            branched("{id: n, type: notify, message: Hi}", "{id: o, type: notify}"),
            at([1, "otherwise", 0], "message"),
        ),
        (STEPS + "  - {id: c, type: condition, value: a.b, otherwise: []}\n", at([0], "cases")),
        (
            STEPS + "  - {id: c, type: condition, value: a.b, cases: {1: x}, otherwise: []}\n",
            at([0], "cases", 0),
        ),
        (HEAD, at(None, "steps")),
        (HEAD + "steps: []\n", at(None, "steps")),
        ("version: 1\nprojects: []\nsteps:\n" + GATE, at(None, "projects")),
        (HEAD + "trigger: {}\nsteps:\n" + GATE, at(None, "trigger", "label")),
        (HEAD + "extra: 1\nsteps:\n" + GATE, at(None)),
        # By what the names mean.
        ("version: 1\nprojects: [web, nope]\nsteps:\n" + GATE, at(None, "projects", 1)),
        (STEPS + GATE + GATE, at([1], "id")),
        (STEPS + "  - {id: a, type: agent, grants: [nope]}\n", at([0], "grants", 0)),
        (
            HEAD + "grants: {g: {read: [/opt/x, ~/.ssh]}}\nsteps:\n" + GATE,
            at(None, "grants", "g", "read", 1),
        ),
        (STEPS + "  - {id: a, type: task, remove: [x, '{{ issue }}']}\n", at([0], "remove", 1)),
        (
            STEPS + "  - {id: a, type: agent, output: {type: object, properties: 1}}\n",
            at([0], "output", "properties"),
        ),
        (
            STEPS + "  - {id: a, type: agent, output: {type: object, required: 1}}\n",
            at([0], "output", "required"),
        ),
        (
            STEPS + AGENT + "    ask: {when: {free: [a]}, questions: free}\n",
            at([0], "ask", "when", "free"),
        ),
        (
            STEPS + AGENT + "    ask: {when: {outcome: [z]}, questions: free}\n",
            at([0], "ask", "when", "outcome"),
        ),
        (
            STEPS + AGENT + "    ask: {when: {outcome: [a]}, questions: free}\n",
            at([0], "ask", "questions"),
        ),
        (
            STEPS + AGENT + "    assess: {when: {outcome: [a]}, kind: nope, reason: free}\n",
            at([0], "assess", "kind"),
        ),
        (
            STEPS + AGENT + "    assess: {when: {outcome: [a]}, kind: outcome, reason: free}\n",
            at([0], "assess", "kind"),
        ),
        (
            STEPS + AGENT + "    assess: {when: {outcome: [z]}, kind: outcome, reason: free}\n",
            at([0], "assess", "when", "outcome"),
        ),
        # A key that is no text or number is told as its text.
        (
            STEPS + AGENT + "    ask: {when: {true: [a]}, questions: free}\n",
            at([0], "ask", "when", "true"),
        ),
        (
            STEPS + AGENT + "    ask: {when: {1.5: [a]}, questions: free}\n",
            at([0], "ask", "when", "1.5"),
        ),
        (STEPS + "  - {id: a, type: agent, prompt: '{{ nope }}'}\n", at([0], "prompt")),
        (STEPS + "  - {id: a, type: issue, comment: '{{ nope }}'}\n", at([0], "comment")),
        (branched("{id: n, type: notify, message: '{{ nope }}'}"), at([1, 1, 0], "message")),
        (
            STEPS + "  - {id: c, type: condition, value: a.b, cases: {k: []}, otherwise: []}\n",
            at([0], "value"),
        ),
        (
            STEPS
            + AGENT
            + "  - {id: c, type: condition, value: triage.free, cases: {a: []}, otherwise: []}\n",
            at([1], "value"),
        ),
        (
            STEPS
            + AGENT
            + "  - id: c\n    type: condition\n    value: triage.outcome\n"
            + "    cases: {a: [], z: []}\n    otherwise: []\n",
            at([1], "cases", 1),
        ),
    ],
)
def test_an_error_about_a_step_or_field_says_where(
    client: TestClient, workflows: Path, text: str, location: dict
) -> None:
    found = validate(client, workflows, text)

    assert found["error"]
    assert found["location"] == location


@pytest.mark.parametrize(
    ("text", "file_id"),
    [
        ("steps: [\n", "flow"),
        ("just text", "flow"),
        (STEPS + GATE, "my flow"),
        (STEPS + GATE, "flow"),  # valid
    ],
)
def test_an_error_about_the_file_as_a_whole_has_no_place(
    client: TestClient, workflows: Path, text: str, file_id: str
) -> None:
    assert validate(client, workflows, text, file_id)["location"] is None


def test_the_error_still_says_what_the_listing_says(client: TestClient, workflows: Path) -> None:
    text = branched("{id: n, type: notify, message: 5}")

    error = validate(client, workflows, text)["error"]

    assert error == "steps[1].cases.a.b c[0].message: 5 is not of type 'string'"
    write_workflow(workflows, "flow", text)
    [listed] = client.get("/api/workflows").json()
    assert listed["unusable_reason"] == error
