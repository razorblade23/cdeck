"""The reference local Triage Workflow, as shipped in `docs/workflows/triage-local.yaml`: the
reference Triage Workflow with one Model step on a local Backend (ADR-0028)."""

import re
import shutil
from pathlib import Path

import yaml
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_backends import add
from test_triage_pipeline import a_triaged_issue
from workflow_helpers import listed

DOCS = Path(__file__).parents[2] / "docs"
LOCAL = DOCS / "workflows" / "triage-local.yaml"
REFERENCE = DOCS / "workflows" / "triage.yaml"
RESEARCH = DOCS / "research" / "local-triage.md"


def steps(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text())["steps"]


def researched_prompt() -> str:
    text = RESEARCH.read_text().split("## The revised prompt")[1]
    block = re.search(r"```text\n(.*?)\n```", text, re.S)
    assert block
    prompt = block.group(1).replace("{issue}", "{{ task }}")
    # The file says Task where the research, done on Issues, said Issue.
    for old, new in (("GitHub Issues", "Tasks"), ("an Issue", "a Task"), ("Issue", "Task")):
        prompt = prompt.replace(old, new)
    return prompt


def without_context(prompt: str) -> str:
    """The prompt as researched: without the local context section ADR-0032 adds before the
    Task, and with the line about what the model can read as it was.
    """
    prompt = prompt.replace(
        "judge from the Task text and the context below.", "judge from the Task text alone."
    )
    return re.sub(r"Open Issues of this Project.*?(?=\{\{ task \}\})", "", prompt, flags=re.S)


def without_values(prompt: str) -> str:
    """The prompt without its account of what the model may say of the Task (the Kinds, the Areas
    and the Efforts, with examples), up to the line `Outcome:`, and with the one word that
    ADR-0061 changed in the opening put back as the research had it.
    """
    for new, old in (
        ("to pick a bigger Effort", "to pick a bigger Track"),
        ("Set `kind`, `effort` and `areas` and say", "Set `track` and say"),
        ("never pick a Kind, an Effort or an outcome", "never pick a Track or an outcome"),
    ):
        prompt = prompt.replace(new, old)
    return re.sub(
        r"\n\n(?:Pick the SMALLEST|You only describe the Task|The Tracks you may).*?(?=\nOutcome:)",
        "",
        prompt,
        flags=re.S,
    ).strip()


def test_it_has_one_model_step_on_the_local_backend_with_the_researched_prompt() -> None:
    first = steps(LOCAL)[0]

    assert first["type"] == "model"
    assert first["backend"] == "local"
    # The researched prompt listed the four Tracks by hand; the file offers `{{ kinds }}` and
    # `{{ areas }}` instead (ADR-0061), so only the part between the opening and the outcomes is
    # left out of the comparison.
    assert "{{ kinds }}" in first["prompt"] and "{{ areas }}" in first["prompt"]
    assert "{{ tracks }}" not in first["prompt"]
    assert without_values(without_context(first["prompt"])) == without_values(researched_prompt())


def test_its_prompt_names_only_the_open_issues_and_the_commits_as_context() -> None:
    prompt = steps(LOCAL)[0]["prompt"]

    assert "{{ open_issues }}" in prompt and "{{ commits }}" in prompt
    assert "{{ files }}" not in prompt and "{{ glossary }}" not in prompt


def test_it_asks_for_the_numbers_of_overlapping_issues_always_and_shows_them_in_notifications():
    first = steps(LOCAL)[0]

    assert first["output"]["required"][-1] == "overlaps"
    assert first["output"]["properties"]["overlaps"] == {
        "type": "array",
        "items": {"type": "integer"},
        "description": "Numbers of open Issues this Task duplicates or overlaps, if any",
    }
    messages = [
        step["message"] for step in yaml.safe_load(LOCAL.read_text())["steps"][1]["otherwise"]
    ]
    assert all("{{ triage.overlaps }}" in message for message in messages)


def test_it_keeps_the_schema_ask_assess_and_branches_of_the_reference_workflow() -> None:
    local, reference = steps(LOCAL), steps(REFERENCE)

    for key in ("ask", "id"):
        assert local[0][key] == reference[0][key]
    # The one difference of `assess` is the `overlaps` key.
    assert local[0]["assess"] == {**reference[0]["assess"], "overlaps": "overlaps"}
    assert "track" not in local[0] and "track" not in reference[0]
    # The one difference of the output is the `overlaps` field ADR-0032 adds.
    output = {**local[0]["output"], "required": local[0]["output"]["required"][:-1]}
    del output["properties"]["overlaps"]
    assert output == reference[0]["output"]
    assert len(local) == len(reference)
    assert [s["id"] for s in local] == [s["id"] for s in reference]


def test_it_is_valid_when_the_local_backend_is_set_and_invalid_when_it_is_not(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    (workflows / "triage.yaml").unlink()
    shutil.copy(LOCAL, workflows / "triage-local.yaml")

    [entry] = listed(client, task["id"])
    assert entry["usable"] is False and "'local'" in entry["unusable_reason"]

    add(client)
    [entry] = listed(client, task["id"])
    assert entry["usable"] is True, entry["unusable_reason"]
