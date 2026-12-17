"""The `track:` declaration on Agent steps (ADR-0026): what makes it valid, and that a Workflow
declaring it may not be a Delegate step's target. It is inert until the engine acts on it.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_creating_task_validation import CREATE, GATE, HEAD, PLAN
from test_delegate_validation import DELEGATE, entry_of
from test_projects import make_project
from test_tasks import make_task
from test_workflow_validation import only_entry
from workflow_helpers import listed, write_workflow

from cdeck.workflows import files

WHEN = "when: {outcome: [needs_info]}"
TRACK = "{" + WHEN + ", value: size, reason: why}"
START = "version: 1\nprojects: [mine]\nsteps:\n"


def tracking(track: str, required: str = "[outcome, size, why]") -> str:
    """A file of one Agent step with this `track`."""
    return (
        START
        + "  - id: triage\n    type: agent\n    changes_files: false\n"
        + f"    track: {track}\n"
        + "    output:\n      type: object\n"
        + f"      required: {required}\n"
        + "      properties:\n"
        + "        outcome: {type: string, enum: [ready, needs_info]}\n"
        + "        size: {type: string, enum: [trivial, small, large, human]}\n"
        + "        part: {type: string, enum: [trivial, nope]}\n"
        + "        why: {type: string}\n"
        + "        count: {type: integer}\n"
        + "        near: {type: array, items: {type: integer}}\n"
        + "        words: {type: array, items: {type: string}}\n"
        + "        plain: {type: array}\n"
    )


OVER = "{" + WHEN + ", value: size, reason: why, overlaps: "
REQ = "[outcome, size, why, near, words]"


def test_an_overlaps_naming_a_required_list_of_integers_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = only_entry(client, tmp_path, workflows, tracking(OVER + "near}", required=REQ))

    assert entry["unusable_reason"] is None


@pytest.mark.parametrize(
    "track",
    [
        TRACK,
        "{when: {outcome: [ready, needs_info]}, value: size, reason: why}",
    ],
)
def test_a_track_of_a_required_enum_of_tracks_and_a_required_text_field_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path, track: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, tracking(track))

    assert entry["unusable_reason"] is None


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (tracking("{value: size, reason: why}"), "'when' is a required property"),
        (tracking("{" + WHEN + ", reason: why}"), "'value' is a required property"),
        (tracking("{" + WHEN + ", value: size}"), "'reason' is a required property"),
        (tracking("{" + WHEN + ", value: size, reason: why, more: 1}"), "more"),
        (tracking("{when: {}, value: size, reason: why}"), "track.when"),
        (tracking("{when: {outcome: needs_info}, value: size, reason: why}"), "track.when.outcome"),
        (
            tracking("{when: {nope: [a]}, value: size, reason: why}"),
            "`track.when` names 'nope', which must be a required `enum`",
        ),
        (
            tracking("{when: {outcome: [maybe]}, value: size, reason: why}"),
            "'maybe', which is not a value",
        ),
        (
            tracking("{" + WHEN + ", value: nope, reason: why}"),
            "`track.value` names 'nope', which must be a required text field",
        ),
        (
            tracking("{" + WHEN + ", value: count, reason: why}", required="[outcome, count, why]"),
            "`track.value` names 'count', which must be a required text field (`type: string`) "
            "or a required `enum`",
        ),
        (
            tracking(TRACK, required="[outcome, why]"),
            "`track.value` names 'size', which must be a required text field",
        ),
        (
            tracking("{" + WHEN + ", value: part, reason: why}", required="[outcome, part, why]"),
            "'nope', which is not a Track",
        ),
        (
            tracking("{" + WHEN + ", value: outcome, reason: why}"),
            "'ready', which is not a Track",
        ),
        (
            tracking("{" + WHEN + ", value: size, reason: nope}"),
            "`track.reason` names 'nope', which must be a required text field",
        ),
        (
            tracking(
                "{" + WHEN + ", value: size, reason: count}", required="[outcome, size, count]"
            ),
            "`track.reason` names 'count', which must be a required text field",
        ),
        (
            tracking(TRACK, required="[outcome, size]"),
            "`track.reason` names 'why', which must be a required text field",
        ),
        (
            START + "  - {id: a, type: agent, track: " + TRACK + "}\n",
            "`track.when` names 'outcome', which must be a required `enum`",
        ),
        (
            tracking(OVER + "nope}", required=REQ),
            "`track.overlaps` names 'nope', which must be a required list of whole numbers",
        ),
        (
            tracking(OVER + "count}", required=REQ),
            "`track.overlaps` names 'count', which must be a required list of whole numbers",
        ),
        (
            tracking(OVER + "words}", required=REQ),
            "`track.overlaps` names 'words', which must be a required list of whole numbers",
        ),
        (
            tracking(OVER + "plain}", required="[outcome, size, why, plain]"),
            "`track.overlaps` names 'plain', which must be a required list of whole numbers",
        ),
        (
            tracking(OVER + "near}"),
            "`track.overlaps` names 'near', which must be a required list of whole numbers",
        ),
        (START + "  - {id: n, type: notify, message: hi, track: {}}\n", "track"),
    ],
)
def test_a_wrong_track_makes_the_file_unusable_and_says_what_is_wrong(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_track_value_may_be_a_required_text_field_without_an_enum(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = only_entry(
        client, tmp_path, workflows, tracking("{" + WHEN + ", value: why, reason: why}")
    )

    assert entry["unusable_reason"] is None


def test_a_hand_written_enum_may_name_an_added_track_once_it_is_added(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = tracking(
        "{" + WHEN + ", value: part, reason: why}", required="[outcome, part, why]"
    ).replace("[trivial, nope]", "[trivial, design]")
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    assert "'design', which is not a Track" in entry["unusable_reason"]

    design = {"name": "design", "description": "Looks.", "place": {"in_order": False}}
    assert client.post("/api/tracks", json=design).status_code == 201

    [entry] = listed(client, task["id"])
    assert entry["unusable_reason"] is None


def test_the_published_schema_describes_track() -> None:
    track = files.schema()["$defs"]["agent"]["properties"]["track"]

    assert track["required"] == ["when", "value", "reason"]
    assert set(track["properties"]) == {"when", "value", "reason", "overlaps"}
    assert track["description"] and all(p["description"] for p in track["properties"].values())


def test_a_delegate_step_may_not_name_a_workflow_that_declares_a_track(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    write_workflow(workflows, "child", tracking(TRACK))

    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE)

    assert entry["usable"] is False
    assert "'child'" in entry["unusable_reason"]
    assert "Track" in entry["unusable_reason"]
