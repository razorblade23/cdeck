"""`keep_model: true` on an Agent or Model step: a model chosen at Dispatch doesn't reach it."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, dispatched, finished, models_given
from stand_in_ollama import StandInOllama
from test_agent_step_runs import succeeds
from test_local_attempts import STEP, set_up
from test_local_fallback import BAD_OUTPUT, claude_answers
from test_projects import make_project
from test_tasks import make_task
from test_workflow_validation import only_entry
from workflow_helpers import write_workflow

# A Project with no GitHub repo and no tests of its own.
OUTPUT = """\
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {type: string, enum: [ready_for_agent, needs_info]}
        comment: {type: string}
"""
MARKED = f"""\
version: 1
name: Essay
projects: [mine]
steps:
  - id: draft
    type: agent
    changes_files: false
    model: opus
    prompt: Draft it.
{OUTPUT}  - id: proofread
    type: agent
    changes_files: false
    model: haiku
    keep_model: true
    prompt: Proofread it.
{OUTPUT}  - id: weigh
    type: model
    model: opus
    keep_model: true
    prompt: Weigh it.
{OUTPUT}"""


def test_a_marked_step_runs_on_its_own_model_and_an_unmarked_one_on_the_dispatch_choice(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "essay", MARKED)
    task = make_task(client, project["id"])
    succeeds(claude)

    done = finished(client, dispatched(client, task["id"], "essay", model="sonnet")["id"])

    assert done["state"] == "completed"
    assert models_given(claude) == ["sonnet", "haiku", "opus"]
    assert [step["attempts"][0]["model"] for step in done["steps"]] == ["sonnet", "haiku", "opus"]


def test_the_fallback_of_a_marked_local_step_uses_its_own_model(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama, claude: Path
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    marked = STEP.replace("    model: haiku\n", "    model: opus\n    keep_model: true\n")
    write_workflow(workflows, "label", marked)
    ollama.answer(BAD_OUTPUT)
    claude_answers(claude, GOOD_OUTPUT)

    done = finished(client, dispatched(client, task["id"], "label", model="sonnet")["id"])

    assert models_given(claude) == ["opus"]
    assert done["steps"][0]["attempts"][1]["model"] == "opus"


HEAD = "version: 1\nprojects: [mine]\nsteps:\n"


@pytest.mark.parametrize(
    ("step", "complaint"),
    [
        ("{id: a, type: agent, keep_model: true}", "Step 'a': `keep_model` needs a `model:`"),
        (
            "{id: a, type: model, keep_model: true, output: {type: object}}",
            "Step 'a': `keep_model` needs a `model:`",
        ),
        ("{id: a, type: agent, model: opus, keep_model: sometimes}", "is not of type 'boolean'"),
        ("{id: a, type: notify, message: Hi, keep_model: true}", "keep_model"),
    ],
)
def test_wrong_use_of_keep_model_is_refused_with_a_reason(
    client: TestClient, tmp_path: Path, workflows: Path, step: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, f"{HEAD}  - {step}\n")

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


@pytest.mark.parametrize(
    "step",
    [
        "{id: a, type: agent, model: opus, keep_model: true, changes_files: false}",
        "{id: a, type: agent, keep_model: false, changes_files: false}",
    ],
)
def test_a_marked_step_with_a_model_and_an_unmarked_one_without_are_valid(
    client: TestClient, tmp_path: Path, workflows: Path, step: str
) -> None:
    assert only_entry(client, tmp_path, workflows, f"{HEAD}  - {step}\n")["usable"] is True


NESTED = """\
version: 1
name: Nested
projects: [mine]
steps:
  - id: draft
    type: agent
    model: opus
    changes_files: false
    output:
      type: object
      required: [outcome]
      properties:
        outcome: {type: string, enum: [go, stop]}
  - id: route
    type: condition
    value: draft.outcome
    cases:
      go:
        - {id: proofread, type: agent, model: haiku, keep_model: true, changes_files: false}
    otherwise:
      - {id: weigh, type: model, model: opus, keep_model: true, output: {type: object}}
"""


def test_the_sheet_names_the_steps_that_keep_their_model(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "nested", NESTED)
    task = make_task(client, project["id"])

    sheet = client.get(f"/api/tasks/{task['id']}/workflows/nested/sheet").json()

    assert sheet["keeps_model"] == ["proofread", "weigh"]
