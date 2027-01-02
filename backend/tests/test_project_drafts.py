"""Submitting a Draft of a Project's Kinds, Areas and Tracks over the web API (ADR-0065)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from project_draft_helpers import (
    AGENT,
    CATCH_ALL,
    HUMAN_RULE,
    INDEXING,
    RESEARCH,
    TRACKS,
    agent_on,
    current,
    kind,
    make_almanac,
    names,
    submit,
    submitted,
    summary_of,
)
from sqlmodel import Session, select
from test_projects import make_project
from test_tasks import make_task
from track_helpers import assess, rule
from workflow_helpers import minimal

from cdeck.board.project_drafts import ProjectDraft


@pytest.fixture
def almanac(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    return make_almanac(client, tmp_path, workflows)


def stored(client: TestClient) -> list[ProjectDraft]:
    with Session(client.app.state.engine) as db:
        return list(db.exec(select(ProjectDraft)))


def draft_of(client: TestClient, project: dict):
    return client.get(f"/api/project-drafts/{project['id']}")


def test_a_draft_adding_a_kind_an_area_and_a_track_using_both_is_stored_and_changes_nothing(
    client: TestClient, almanac: dict
) -> None:
    headers, task_id = agent_on(client, almanac)
    kinds = [*almanac["kinds"], kind("Translate", "Into  another\nlanguage.")]
    areas = [*almanac["areas"], kind("glossary")]
    translating = rule("translating", "human", kinds=["translate"], areas=["glossary"])
    tracks = [HUMAN_RULE, translating, RESEARCH, INDEXING, CATCH_ALL]

    body = submitted(
        client,
        almanac,
        headers,
        kinds=kinds,
        areas=areas,
        tracks=tracks,
        reason="  Adds translating.  ",
    )

    assert (body["project_id"], body["task_id"]) == (almanac["id"], task_id)
    assert body["reason"] == "Adds translating."
    assert body["version"] == almanac["lists_version"]
    assert body["kinds"][-1] == {
        "name": "translate",
        "description": "Into another language.",
        "built_in": False,
    }
    assert names(body["areas"]) == ["chapters", "index", "glossary"]
    assert body["tracks"][1] == translating
    assert body["created_at"]
    assert draft_of(client, almanac).json() == body
    assert client.get("/api/project-drafts", headers=AGENT).json() == [body]
    assert current(client, almanac) == almanac


@pytest.mark.parametrize("left_out", ["kinds", "areas", "tracks"])
def test_a_list_left_out_is_kept(client: TestClient, almanac: dict, left_out: str) -> None:
    given = {name: almanac[name] for name in ("kinds", "areas", "tracks") if name != left_out}

    body = submitted(client, almanac, **given)

    assert body[left_out] == almanac[left_out]


def test_built_in_descriptions_left_as_shipped_are_stored_without_them(
    client: TestClient, almanac: dict
) -> None:
    submitted(client, almanac, kinds=almanac["kinds"])

    [draft] = stored(client)
    assert [k["description"] for k in draft.kinds[:2]] == [None, None]


@pytest.mark.parametrize(
    ("lists", "reason"),
    [
        ({"tracks": [HUMAN_RULE, rule("x", "human", areas=["maps"]), CATCH_ALL]}, "value_unknown"),
        ({"tracks": [rule("human", "human", kinds=["research"]), CATCH_ALL]}, "first_rule"),
        ({"tracks": [HUMAN_RULE, CATCH_ALL, RESEARCH]}, "catch_all"),
        ({"areas": [kind("chapters")]}, "value_unknown"),
        ({"areas": [kind("Not a name")]}, "area_name_invalid"),
        ({"kinds": [kind("research")]}, "kind_built_in"),
    ],
)
def test_lists_a_save_would_refuse_are_refused_with_its_reason(
    client: TestClient, almanac: dict, lists: dict, reason: str
) -> None:
    response = submit(client, almanac, **lists)

    saved = client.patch(f"/api/projects/{almanac['id']}", json=lists)
    assert response.json()["reason"].endswith(reason), response.text
    assert stored(client) == []
    if "areas" not in lists or reason != "value_unknown":
        assert (response.status_code, response.json()) == (saved.status_code, saved.json())


@pytest.mark.parametrize(
    "body",
    [
        {"area": []},
        {"tracks": [HUMAN_RULE, {"name": "x", "workflow": "human", "area": ["index"]}, CATCH_ALL]},
        {"areas": [{"name": "maps", "description": "Maps.", "colour": "red"}]},
        {"kinds": [{"name": "maps", "description": "Maps.", "builtin": True}]},
    ],
)
def test_a_field_that_is_not_one_is_refused(client: TestClient, almanac: dict, body: dict) -> None:
    response = submit(client, almanac, **{"areas": almanac["areas"], **body})

    assert response.status_code == 422
    assert stored(client) == []


def test_without_any_list_or_reason_it_is_refused(client: TestClient, almanac: dict) -> None:
    empty = submit(client, almanac, kinds=None)
    unsaid = submit(client, almanac, areas=[], reason="  ")

    assert (empty.status_code, empty.json()["reason"]) == (422, "project_draft_empty")
    assert (unsaid.status_code, unsaid.json()["reason"]) == (422, "draft_reason_empty")
    assert stored(client) == []


def test_only_an_agent_in_a_session_of_the_project_may_submit(
    client: TestClient, almanac: dict, tmp_path: Path
) -> None:
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other = make_project(client, other_dir, "other")
    elsewhere, _ = agent_on(client, other)
    here, _ = agent_on(client, almanac)

    for headers in (
        {},
        AGENT,
        {**AGENT, "X-Cdeck-Session": "999"},
        elsewhere,
        {"X-Cdeck-Session": here["X-Cdeck-Session"]},
    ):
        response = submit(client, almanac, headers, areas=almanac["areas"])
        assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
        assert "Agent" in response.json()["message"]
    assert stored(client) == []


def test_an_archived_project_takes_no_draft(client: TestClient, almanac: dict) -> None:
    headers, task_id = agent_on(client, almanac)
    assert client.post(f"/api/projects/{almanac['id']}/archive").is_success

    response = submit(client, almanac, headers, areas=almanac["areas"])

    assert (response.status_code, response.json()["reason"]) == (409, "project_archived")


def test_an_agent_may_not_save_or_discard(client: TestClient, almanac: dict) -> None:
    headers, _ = agent_on(client, almanac)
    submitted(client, almanac, headers, areas=almanac["areas"])

    saved = client.patch(
        f"/api/projects/{almanac['id']}", json={"areas": almanac["areas"]}, headers=headers
    )
    discarded = client.delete(f"/api/project-drafts/{almanac['id']}", headers=headers)

    for response in (saved, discarded):
        assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert len(stored(client)) == 1


def test_a_second_draft_replaces_the_first_and_is_kept_when_the_first_is_discarded(
    client: TestClient, almanac: dict
) -> None:
    first = submitted(client, almanac, areas=almanac["areas"], reason="First.")
    second = submitted(client, almanac, areas=almanac["areas"], reason="Second.")

    assert [d.reason for d in stored(client)] == ["Second."]
    path = f"/api/project-drafts/{almanac['id']}"
    refused = client.delete(path, params={"submitted": first["created_at"]})
    assert (refused.status_code, refused.json()["reason"]) == (409, "draft_replaced")
    assert len(stored(client)) == 1
    assert client.delete(path, params={"submitted": second["created_at"]}).status_code == 204
    assert stored(client) == []


def test_no_draft_is_not_found(client: TestClient, almanac: dict) -> None:
    path = f"/api/project-drafts/{almanac['id']}"

    for response in (client.get(path), client.get(f"{path}/summary"), client.delete(path)):
        assert (response.status_code, response.json()["reason"]) == (404, "no_project_draft")


def test_deleting_the_task_that_wrote_it_drops_the_draft(client: TestClient, almanac: dict) -> None:
    headers, task_id = agent_on(client, almanac)
    submitted(client, almanac, headers, areas=almanac["areas"])

    assert client.delete(f"/api/tasks/{task_id}").is_success

    assert stored(client) == []


def test_other_settings_do_not_make_it_stale_and_any_list_does(
    client: TestClient, almanac: dict
) -> None:
    submitted(client, almanac, areas=almanac["areas"])
    path = f"/api/projects/{almanac['id']}"

    renamed = client.patch(path, json={"name": "yearbook", "colour": "#112233"})
    assert renamed.json()["lists_version"] == almanac["lists_version"]
    assert summary_of(client, almanac)["stale"] is False

    seen = {almanac["lists_version"]}
    for change in (
        {"kinds": [*almanac["kinds"], kind("proof")]},
        {"areas": [*almanac["areas"], kind("maps")]},
        {"tracks": [HUMAN_RULE, INDEXING, RESEARCH, CATCH_ALL]},
    ):
        version = client.patch(path, json=change).json()["lists_version"]
        assert version not in seen
        seen.add(version)
        assert summary_of(client, almanac)["stale"] is True


def test_an_old_version_in_the_submit_is_stale(client: TestClient, almanac: dict) -> None:
    client.patch(
        f"/api/projects/{almanac['id']}", json={"areas": [*almanac["areas"], kind("maps")]}
    )

    body = submitted(client, almanac, tracks=TRACKS, version=almanac["lists_version"])

    assert body["version"] == almanac["lists_version"]
    assert summary_of(client, almanac)["stale"] is True


def test_routing_and_the_card_use_the_current_lists_after_a_submit(
    client: TestClient, almanac: dict
) -> None:
    task = make_task(client, almanac["id"], "Index the plates")
    assess(client, task["id"], "research", areas=["index"])
    headers, _ = agent_on(client, almanac)
    picks = client.get(f"/api/projects/{almanac['id']}/track-picks").json()

    submitted(client, almanac, headers, tracks=[HUMAN_RULE, INDEXING, RESEARCH, CATCH_ALL])

    assert client.get(f"/api/projects/{almanac['id']}/track-picks").json() == picks
    assert current(client, almanac) == almanac


def test_a_track_naming_a_missing_workflow_saves_once_the_workflow_is_there(
    client: TestClient, almanac: dict, workflows: Path
) -> None:
    tracks = [HUMAN_RULE, RESEARCH, rule("copy", "proofread", kinds=["copyedit"]), CATCH_ALL]
    body = submitted(client, almanac, tracks=tracks)
    path = f"/api/projects/{almanac['id']}"
    lists = {name: body[name] for name in ("kinds", "areas", "tracks")}

    [blocking] = summary_of(client, almanac)["blocks_save"]
    refused = client.patch(path, json=lists)
    assert (refused.status_code, refused.json()["message"]) == (422, blocking)

    minimal(workflows, "proofread", "almanac")
    assert summary_of(client, almanac)["blocks_save"] == []
    assert client.patch(path, json=lists).status_code == 200


def test_a_draft_keeps_the_priorities_it_gives_and_a_track_without_one_is_normal(
    client: TestClient, almanac: dict
) -> None:
    raised = {**RESEARCH, "priority": "high"}
    unsaid = {k: v for k, v in INDEXING.items() if k != "priority"}

    body = submitted(client, almanac, tracks=[HUMAN_RULE, raised, unsaid, CATCH_ALL])

    assert [t["priority"] for t in body["tracks"]] == [None, "high", "normal", "normal"]
    assert draft_of(client, almanac).json() == body


def test_a_draft_with_an_unknown_priority_is_refused_at_its_track(
    client: TestClient, almanac: dict
) -> None:
    tracks = [HUMAN_RULE, {**RESEARCH, "priority": "now"}, CATCH_ALL]

    refused = submit(client, almanac, tracks=tracks)

    body = refused.json()
    assert (refused.status_code, body["reason"]) == (422, "track_priority_unknown")
    assert (body["field"], body["place"]) == ("tracks", 1)
    assert stored(client) == []
