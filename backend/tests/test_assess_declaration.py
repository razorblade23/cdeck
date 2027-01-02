"""The `assess:` declaration on Agent and Model steps (ADR-0061): what makes it valid, that
`track:` is refused with what to write instead, and that a Workflow declaring it may not be a
Delegate step's target.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_backends import add as add_backend
from test_creating_task_validation import CREATE, GATE, HEAD, PLAN
from test_delegate_validation import DELEGATE, entry_of
from test_projects import make_project
from test_tasks import make_task
from test_workflow_validation import only_entry
from track_helpers import add_kinds
from workflow_helpers import listed, write_workflow

from cdeck.workflows import files, step_sentences

WHEN = "when: {outcome: [needs_info]}"
ASSESS = "{" + WHEN + ", kind: kind, effort: effort, areas: areas, reason: why}"
START = "version: 1\nprojects: [mine]\nsteps:\n"
REQ = "[outcome, kind, effort, areas, why]"


def assessing(assess: str, required: str = REQ, kind: str = "{type: string}") -> str:
    """A file of one Agent step with this `assess`."""
    return (
        START
        + "  - id: triage\n    type: agent\n    changes_files: false\n"
        + f"    assess: {assess}\n"
        + "    output:\n      type: object\n"
        + f"      required: {required}\n"
        + "      properties:\n"
        + "        outcome: {type: string, enum: [ready, needs_info]}\n"
        + f"        kind: {kind}\n"
        + "        effort: {type: string, enum: [trivial, small, large]}\n"
        + "        other_effort: {type: string, enum: [small, huge]}\n"
        + "        words: {type: array, items: {type: string}}\n"
        + "        areas: {type: array, items: {type: string}}\n"
        + "        bad_areas: {type: array, items: {type: integer}}\n"
        + "        why: {type: string}\n"
        + "        count: {type: integer}\n"
        + "        near: {type: array, items: {type: integer}}\n"
    )


def with_over(name: str) -> str:
    return "{" + WHEN + ", kind: kind, effort: effort, reason: why, overlaps: " + name + "}"


def test_an_assess_naming_text_fields_for_the_kind_and_the_areas_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = only_entry(client, tmp_path, workflows, assessing(ASSESS))

    assert entry["unusable_reason"] is None


@pytest.mark.parametrize(
    "assess",
    [
        "{" + WHEN + ", effort: effort, reason: why}",  # an Escalate gives only what it revises
        "{" + WHEN + ", kind: kind, reason: why}",
        "{" + WHEN + ", areas: areas, reason: why}",
        "{when: {outcome: [ready, needs_info]}, kind: kind, effort: effort, reason: why}",
    ],
)
def test_an_assess_may_give_only_some_of_the_parts(
    client: TestClient, tmp_path: Path, workflows: Path, assess: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, assessing(assess))

    assert entry["unusable_reason"] is None


def test_an_overlaps_naming_a_required_list_of_integers_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = assessing(with_over("near"), required="[outcome, kind, effort, why, near]")

    assert only_entry(client, tmp_path, workflows, text)["unusable_reason"] is None


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (assessing("{kind: kind, reason: why}"), "'when' is a required property"),
        (assessing("{" + WHEN + ", kind: kind}"), "'reason' is a required property"),
        (assessing("{" + WHEN + ", reason: why}"), "One of 'kind', 'effort', 'areas' is required"),
        (assessing("{" + WHEN + ", kind: kind, reason: why, more: 1}"), "more"),
        (assessing("{when: {}, kind: kind, reason: why}"), "assess.when"),
        (
            assessing("{when: {nope: [a]}, kind: kind, reason: why}"),
            "`assess.when` names 'nope', which must be a required `enum`",
        ),
        (
            assessing("{when: {outcome: [maybe]}, kind: kind, reason: why}"),
            "'maybe', which is not a value",
        ),
        (
            assessing("{" + WHEN + ", kind: nope, reason: why}"),
            "`assess.kind` names 'nope', which must be a text field",
        ),
        (
            assessing("{" + WHEN + ", kind: count, reason: why}"),
            "`assess.kind` names 'count', which must be a text field",
        ),
        (
            assessing(ASSESS, kind="{type: string, enum: [technical, poetry]}"),
            "`assess.kind` names 'kind', whose `enum` has 'poetry', which is not a Kind "
            "of the Projects the file names (technical, human)",
        ),
        (
            assessing("{" + WHEN + ", effort: nope, reason: why}"),
            "`assess.effort` names 'nope', which must be a text field",
        ),
        (
            assessing("{" + WHEN + ", effort: why, reason: why}"),
            "`assess.effort` names 'why', which must be a text field (`type: string`) of the "
            "step's `output` with an `enum` of trivial, small, large",
        ),
        (
            assessing("{" + WHEN + ", effort: other_effort, reason: why}"),
            "'huge', which is not an Effort",
        ),
        (
            assessing("{" + WHEN + ", areas: why, reason: why}"),
            "`assess.areas` names 'why', which must be a list of text",
        ),
        (
            assessing("{" + WHEN + ", areas: bad_areas, reason: why}"),
            "`assess.areas` names 'bad_areas', which must be a list of text",
        ),
        (
            assessing("{" + WHEN + ", kind: kind, reason: nope}"),
            "`assess.reason` names 'nope', which must be a required text field",
        ),
        (
            assessing("{" + WHEN + ", kind: kind, reason: count}", required="[outcome, count]"),
            "`assess.reason` names 'count', which must be a required text field",
        ),
        (
            assessing("{" + WHEN + ", kind: kind, reason: why}", required="[outcome, kind]"),
            "`assess.reason` names 'why', which must be a required text field",
        ),
        (
            START + "  - {id: a, type: agent, assess: " + ASSESS + "}\n",
            "`assess.when` names 'outcome', which must be a required `enum`",
        ),
        (
            assessing(with_over("nope"), required="[outcome, kind, effort, why]"),
            "`assess.overlaps` names 'nope', which must be a required list of whole numbers",
        ),
        (
            assessing(with_over("words"), required="[outcome, kind, effort, why, words]"),
            "`assess.overlaps` names 'words', which must be a required list of whole numbers",
        ),
        (
            assessing(with_over("near"), required="[outcome, kind, effort, why]"),
            "`assess.overlaps` names 'near', which must be a required list of whole numbers",
        ),
        (START + "  - {id: n, type: notify, message: hi, assess: {}}\n", "assess"),
    ],
)
def test_a_wrong_assess_makes_the_file_unusable_and_says_what_is_wrong(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_track_is_refused_and_the_message_says_to_use_assess(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = assessing(ASSESS).replace("    assess:", "    track:")

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "`track` is now `assess`" in entry["unusable_reason"]
    assert "Step 'triage'" in entry["unusable_reason"]


def test_a_track_inside_a_condition_branch_is_refused_too(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        START
        + "  - id: route\n    type: condition\n    value: x.y\n    cases: {}\n"
        + "    otherwise:\n      - {id: a, type: notify, message: hi, track: {}}\n"
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "`track` is now `assess`" in entry["unusable_reason"]


@pytest.mark.parametrize("kind", ["{type: string}", "{type: string, enum: [technical]}"])
def test_the_kind_may_be_a_text_field_without_an_enum_or_an_enum_of_kinds(
    client: TestClient, tmp_path: Path, workflows: Path, kind: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, assessing(ASSESS, kind=kind))

    assert entry["unusable_reason"] is None


def test_a_hand_written_enum_of_a_kind_added_later_is_valid_once_it_is_added(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = assessing(ASSESS, kind="{type: string, enum: [technical, design]}")
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    assert "'design', which is not a Kind" in entry["unusable_reason"]

    add_kinds(client, project["id"], design="Looks.")

    [entry] = listed(client, task["id"])
    assert entry["unusable_reason"] is None


def test_a_hand_written_enum_may_mix_the_kinds_of_the_projects_the_file_names(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    mine = make_project(client, tmp_path, "mine")
    other = make_project(client, tmp_path, "other")
    outside = make_project(client, tmp_path, "outside")
    add_kinds(client, mine["id"], design="Looks.")
    add_kinds(client, other["id"], research="Reading.")
    add_kinds(client, outside["id"], sales="Selling.")
    task = make_task(client, mine["id"])
    text = assessing(ASSESS, kind="{type: string, enum: [design, research]}").replace(
        "projects: [mine]", "projects: [mine, other]"
    )
    write_workflow(workflows, "flow", text)

    [entry] = listed(client, task["id"])
    assert entry["unusable_reason"] is None

    write_workflow(workflows, "flow", text.replace("[design, research]", "[design, sales]"))
    [entry] = listed(client, task["id"])
    assert (
        "'sales', which is not a Kind of the Projects the file names "
        "(technical, human, design, research)" in entry["unusable_reason"]
    )


def test_a_hand_written_enum_of_areas_must_name_areas_of_the_projects_the_file_names(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = assessing(ASSESS).replace(
        "areas: {type: array, items: {type: string}}",
        "areas: {type: array, items: {type: string, enum: [auth, finance]}}",
    )
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    assert "'auth', which is not an Area" in entry["unusable_reason"]

    areas = [{"name": n, "description": f"The {n}."} for n in ("auth", "finance")]
    assert client.patch(f"/api/projects/{project['id']}", json={"areas": areas}).is_success

    [entry] = listed(client, task["id"])
    assert entry["unusable_reason"] is None


def test_the_published_schema_describes_assess() -> None:
    assess = files.schema()["$defs"]["agent"]["properties"]["assess"]

    assert assess["required"] == ["when", "reason"]
    assert set(assess["properties"]) == {
        "when",
        "kind",
        "effort",
        "areas",
        "reason",
        "note",
        "suggest",
        "overlaps",
    }
    assert assess["description"] and all(p["description"] for p in assess["properties"].values())
    assert "track" not in files.schema()["$defs"]["agent"]["properties"]


def test_a_delegate_step_may_not_name_a_workflow_that_declares_assess(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    write_workflow(workflows, "child", assessing(ASSESS))

    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE)

    assert entry["usable"] is False
    assert "'child'" in entry["unusable_reason"]
    assert "declares `assess`" in entry["unusable_reason"]


def test_a_workflow_naming_a_new_kind_and_area_can_be_picked_in_the_request_that_adds_them(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    text = assessing(ASSESS, kind="{type: string, enum: [design, technical]}").replace(
        "areas: {type: array, items: {type: string}}",
        "areas: {type: array, items: {type: string, enum: [ui]}}",
    )
    assert "enum: [ui]" in text
    write_workflow(workflows, "looks", text)
    url = f"/api/projects/{project['id']}"
    kinds = [*project["kinds"], {"name": "design", "description": "Looks."}]
    areas = [{"name": "ui", "description": "Pages."}]
    first, last = project["tracks"]
    tracks = [first, {"name": "looks", "workflow": "looks", "kinds": ["design"]}, last]

    without = client.patch(url, json={"tracks": [first, last], "triage_workflow": "looks"})
    added = client.patch(url, json={"kinds": kinds, "areas": areas, "tracks": tracks})
    dropped = client.patch(
        url,
        json={"kinds": project["kinds"], "tracks": [first, last], "triage_workflow": "looks"},
    )

    assert (without.status_code, without.json()["reason"]) == (422, "track_pick_invalid")
    assert added.status_code == 200, added.text
    # Picked anew in the request that takes away the Kind it names.
    assert (dropped.status_code, dropped.json()["reason"]) == (422, "track_pick_invalid")


def noted(field: str) -> str:
    return "{" + WHEN + ", kind: kind, reason: why, note: " + field + "}"


def test_an_assess_may_name_a_text_field_for_the_note(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = only_entry(client, tmp_path, workflows, assessing(noted("why")))

    assert entry["unusable_reason"] is None


@pytest.mark.parametrize("field", ["nope", "count", "areas"])
def test_a_note_naming_no_text_field_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, field: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, assessing(noted(field)))

    assert f"`assess.note` names '{field}', which must be a text field" in entry["unusable_reason"]


@pytest.mark.parametrize("backend", ["", "    backend: local\n"])
def test_a_model_step_may_name_a_note_only_without_a_backend(
    client: TestClient, tmp_path: Path, workflows: Path, backend: str
) -> None:
    add_backend(client, name="local")
    text = assessing(noted("why")).replace(
        "    type: agent\n    changes_files: false\n",
        f"    type: model\n    prompt: Triage it.\n{backend}",
    )

    entry = only_entry(client, tmp_path, workflows, text)

    if backend:
        assert "`assess.note` is not for a Model step with a `backend`" in entry["unusable_reason"]
    else:
        assert entry["unusable_reason"] is None


def test_the_sentence_of_a_step_says_that_it_leaves_a_note() -> None:
    step = {"id": "triage", "type": "agent", "assess": {"note": "found"}}

    said = step_sentences.sentences({"steps": [step, {**step, "id": "ask", "type": "model"}]})

    for sentence in said.values():
        assert sentence.endswith("Leaves what it found, its `found`, as a Note on the Task.")


def suggesting(value: str, reason: str, related: str) -> str:
    named = f"suggest: {{value: {value}, reason: {reason}, related: {related}}}"
    return "{" + WHEN + ", kind: kind, reason: why, " + named + "}"


def with_suggestion(value: str = "verdict", reason: str = "why", related: str = "tasks") -> str:
    return (
        assessing(suggesting(value, reason, related))
        .replace(
            "areas: {type: array, items: {type: string}}",
            "areas: {type: array, items: {type: string}}\n"
            "        tasks: {type: array, items: {type: integer}}\n"
            "        verdict: {type: string, enum: [none, duplicate]}",
        )
        .replace("required: [", "required: [verdict, ")
    )


def test_an_assess_may_declare_a_suggestion(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = only_entry(client, tmp_path, workflows, with_suggestion())

    assert entry["unusable_reason"] is None


@pytest.mark.parametrize(
    ("named", "said"),
    [
        ({"value": "why"}, "`assess.suggest.value` names 'why', which must be a required `enum`"),
        ({"reason": "tasks"}, "`assess.suggest.reason` names 'tasks', which must be a text"),
        ({"related": "areas"}, "`assess.suggest.related` names 'areas', which must be a list"),
        ({"related": "nope"}, "`assess.suggest.related` names 'nope', which must be a list"),
    ],
)
def test_a_suggestion_naming_the_wrong_field_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, named: dict, said: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, with_suggestion(**named))

    assert said in entry["unusable_reason"]


def test_a_suggestion_on_a_model_step_with_a_backend_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    add_backend(client, name="local")
    text = with_suggestion().replace(
        "    type: agent\n    changes_files: false\n",
        "    type: model\n    prompt: Triage it.\n    backend: local\n",
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert "`assess.suggest` is not for a Model step with a `backend`" in entry["unusable_reason"]


def test_the_sentence_of_a_step_says_that_it_may_wait_over_a_suggestion() -> None:
    suggest = {"value": "verdict", "reason": "why", "related": "tasks"}
    step = {"id": "triage", "type": "agent", "assess": {"suggest": suggest}}

    [sentence] = step_sentences.sentences({"steps": [step]}).values()

    assert sentence.endswith(
        "Where its `verdict` says that the Task should not be done, or is blocked by "
        "another, the Run waits at a Gate for you."
    )
