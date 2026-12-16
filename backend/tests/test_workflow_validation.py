"""What makes a Workflow file valid, as its listing tells."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

from cdeck.workflows import files

HEAD = "version: 1\nprojects: [mine]\n"
GATE = "  - {id: ask, type: gate, message: Go, answers: [go, no]}\n"
AGENT_WITH_OUTCOME = """\
  - id: triage
    type: agent
    changes_files: false
    output:
      type: object
      required: [outcome]
      properties:
        outcome: {type: string, enum: [a, b]}
        free: {type: string}
"""


def only_entry(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    return entry


def test_the_reference_pipeline_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (Path(__file__).parent / "triage_and_implement.yaml").read_text()

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["name"] == "triage and implement"
    # It is refused for the Task only for what the Task lacks, not for what the file says.
    assert "Local" in entry["unusable_reason"]
    assert "Parallel Sessions" in entry["unusable_reason"]


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        ("projects: [mine]\nsteps:\n" + GATE, "version"),
        ("version: 2\nprojects: [mine]\nsteps:\n" + GATE, "1"),
        ("version: 1\nsteps:\n" + GATE, "projects"),
        ("version: 1\nprojects: []\nsteps:\n" + GATE, "projects"),
        ("version: 1\nprojects: all\nsteps:\n" + GATE, "projects"),
        (HEAD + "steps:\n" + GATE + "extra: 1\n", "extra"),
        (HEAD, "steps"),
        (HEAD + "steps: []\n", "steps"),
        (HEAD + "steps:\n  - {id: a, type: shout}\n", "shout"),
        (HEAD + "steps:\n  - {type: gate, message: Go, answers: [go]}\n", "id"),
        (HEAD + "steps:\n  - {id: a, type: gate, message: Go, answers: [go], oops: 1}\n", "oops"),
        (HEAD + "steps:\n  - {id: a, type: gate, message: Go}\n", "answers"),
        (HEAD + "steps:\n  - {id: a, type: gate, message: Go, answers: []}\n", "answers"),
        (HEAD + "steps:\n  - {id: a, type: gate, answers: [go]}\n", "message"),
        (HEAD + "steps:\n  - {id: a, type: notify}\n", "message"),
        (HEAD + "steps:\n  - {id: a, type: issue}\n", "comment"),
        (HEAD + "steps:\n  - {id: a, type: agent, bash: ls}\n", "bash"),
        (HEAD + "steps:\n  - {id: a, type: agent, mcp: {}}\n", "mcp"),
        (HEAD + "grants:\n  g: {sandbox: false}\nsteps:\n" + GATE, "sandbox"),
        (HEAD + "grants:\n  g: {mcp_servers: {x: {}}}\nsteps:\n" + GATE, "mcp_servers"),
        (HEAD + "grants:\n  g: {env: {TOKEN: x}}\nsteps:\n" + GATE, "env"),
        (HEAD + "grants:\n  g: {token: abc}\nsteps:\n" + GATE, "token"),
        (HEAD + "grants:\n  g: {usd: 100}\nsteps:\n" + GATE, "usd"),
        (HEAD + "grants:\n  g: {minutes: 999}\nsteps:\n" + GATE, "minutes"),
        (HEAD + "grants:\n  g: {unsandboxed: true}\nsteps:\n" + GATE, "unsandboxed"),
        (HEAD + "grants:\n  g: {domains: pypi.org}\nsteps:\n" + GATE, "domains"),
        (HEAD + "grants:\n  g: {command_minutes: 0}\nsteps:\n" + GATE, "command_minutes"),
        (HEAD + "steps:\n  - {id: a, type: agent, limits: {minutes: 0}}\n", "minutes"),
        (HEAD + "steps:\n  - {id: a, type: condition, value: x.y, cases: {k: []}}\n", "otherwise"),
    ],
)
def test_a_file_the_schema_forbids_is_unusable_with_the_place_it_is_wrong(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def notify(message: str) -> str:
    return f"  - {{id: n, type: notify, message: '{message}'}}\n"


def condition(value: str) -> str:
    return f"  - {{id: c, type: condition, value: {value}, cases: {{a: []}}, otherwise: []}}\n"


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (HEAD + "steps:\n" + GATE + GATE, "more than once"),
        (HEAD + "steps:\n  - {id: a, type: agent, grants: [nope]}\n", "nope"),
        (HEAD + "steps:\n" + notify("{{ later.x }}"), "later.x"),
        (HEAD + "steps:\n" + notify("{{ issue | upper }}"), "upper"),
        (HEAD + "steps:\n  - {id: a, type: task, add: ['{{ task.title }}']}\n", "literal"),
        (HEAD + "steps:\n" + AGENT_WITH_OUTCOME + notify("{{ triage.nope }}"), "triage.nope"),
        (HEAD + "steps:\n" + notify("{{ n.x }}"), "n.x"),
        (HEAD + "steps:\n" + AGENT_WITH_OUTCOME + condition("triage.free"), "required `enum`"),
        (HEAD + "steps:\n" + AGENT_WITH_OUTCOME + condition("nobody.outcome"), "nobody.outcome"),
    ],
)
def test_a_file_whose_names_do_not_resolve_is_unusable_with_the_reason(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_value_made_in_a_branch_cannot_be_named_after_the_condition(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "steps:\n"
        + AGENT_WITH_OUTCOME
        + "  - id: c\n    type: condition\n    value: triage.outcome\n    cases:\n"
        + "      a:\n        - {id: ask, type: gate, message: Go, answers: [go]}\n"
        + "    otherwise: []\n"
        + notify("{{ ask.answer }}")
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "ask.answer" in entry["unusable_reason"]


def test_a_gates_answer_and_a_required_enum_can_be_named_inside_a_branch(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "steps:\n"
        + AGENT_WITH_OUTCOME
        + GATE
        + "  - id: c\n    type: condition\n    value: triage.outcome\n    cases:\n"
        + "      a:\n        - {id: n, type: notify, message: '{{ ask.answer }} {{ ask.note }}'}\n"
        + "    otherwise: []\n"
        + "  - {id: d, type: condition, value: ask.answer, cases: {go: []}, otherwise: []}\n"
        + notify("{{ task.title }} {{ triage.outcome }}").replace("id: n", "id: m")
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["unusable_reason"] is None


def test_yes_and_no_are_text_and_not_booleans(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "steps:\n  - {id: a, type: gate, message: Go, answers: [yes, no]}\n"

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["unusable_reason"] is None


def test_a_step_may_name_several_grants(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "grants:\n  a: {domains: [pypi.org]}\n  b: {web_tools: true}\n"
        + "steps:\n  - {id: s, type: agent, changes_files: false, grants: [a, b]}\n"
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is True


def asking(ask: str, required: str = "[outcome, more, text, count]") -> str:
    """A file of one Agent step with this `ask`."""
    return (
        HEAD
        + "steps:\n  - id: triage\n    type: agent\n    changes_files: false\n"
        + f"    ask: {ask}\n"
        + "    output:\n      type: object\n"
        + f"      required: {required}\n"
        + "      properties:\n"
        + "        outcome: {type: string, enum: [ready, needs_info]}\n"
        + "        more: {type: boolean, enum: [true, false]}\n"
        + "        text: {type: string}\n"
        + "        count: {type: integer}\n"
    )


WHEN = "when: {outcome: [needs_info]}"


@pytest.mark.parametrize(
    "ask",
    [
        "{" + WHEN + ", questions: text}",
        "{when: {outcome: [needs_info, ready], more: ['true']}, questions: text}",
    ],
)
def test_an_ask_of_required_enums_and_a_required_text_field_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path, ask: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, asking(ask))

    assert entry["unusable_reason"] is None


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (asking("{questions: text}"), "'when' is a required property"),
        (asking("{" + WHEN + "}"), "'questions' is a required property"),
        (asking("{" + WHEN + ", questions: text, rounds: 2}"), "rounds"),
        (asking("{when: {}, questions: text}"), "ask.when"),
        (asking("{when: {outcome: needs_info}, questions: text}"), "ask.when.outcome"),
        (asking("{when: {nope: [a]}, questions: text}"), "'nope', which must be a required `enum`"),
        (asking("{when: {text: [a]}, questions: text}"), "'text', which must be a required `enum`"),
        (
            asking("{" + WHEN + ", questions: text}", required="[text]"),
            "'outcome', which must be a required `enum`",
        ),
        (asking("{when: {outcome: [maybe]}, questions: text}"), "'maybe', which is not a value"),
        (asking("{" + WHEN + ", questions: nope}"), "'nope', which must be a required text field"),
        (asking("{" + WHEN + ", questions: count}"), "'count', which must be a required text"),
        (
            asking("{" + WHEN + ", questions: text}", required="[outcome]"),
            "'text', which must be a required text field",
        ),
        (
            HEAD + "steps:\n  - {id: a, type: agent, ask: {" + WHEN + ", questions: text}}\n",
            "required `enum`",
        ),
        (HEAD + "steps:\n  - {id: n, type: notify, message: hi, ask: {}}\n", "ask"),
    ],
)
def test_a_wrong_ask_makes_the_file_unusable_and_says_what_is_wrong(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_the_published_schema_describes_ask(client: TestClient) -> None:
    agent = client.get("/api/workflow-schema").json()["$defs"]["agent"]

    ask = agent["properties"]["ask"]

    assert ask["required"] == ["when", "questions"]
    assert set(ask["properties"]) == {"when", "questions"}
    assert ask["description"] and all(p["description"] for p in ask["properties"].values())


def test_the_published_schema_is_itself_a_valid_json_schema() -> None:
    Draft202012Validator.check_schema(files.schema())
