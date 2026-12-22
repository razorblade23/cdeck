"""Kinds (ADR-0061): a Project's own ordered list, saved whole through the Project API, with the
built-in `technical` and `human` in every one.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import moved
from test_project_tracks import CATCH_ALL, HUMAN_RULE
from test_projects import make_project
from test_tasks import make_task
from track_helpers import assess, project_of, rule

from cdeck.board import built_in_kinds, kinds

AGENT = {"X-Cdeck-Author": "agent"}


def kind(name: str, description: str = "Covers it.") -> dict:
    return {"name": name, "description": description}


BUILT_IN = [kind("technical", "Code."), kind("human", "Yours.")]


def save(client: TestClient, project_id: int, value: list[dict], **kw):
    return client.patch(f"/api/projects/{project_id}", json={"kinds": value}, **kw)


def names(client: TestClient, project_id: int) -> list[str]:
    return [k["name"] for k in project_of(client, project_id)["kinds"]]


def descriptions(client: TestClient, project_id: int) -> dict[str, str]:
    return {k["name"]: k["description"] for k in project_of(client, project_id)["kinds"]}


def test_a_new_project_has_the_two_built_in_kinds(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert project["kinds"] == [
        {"name": name, "description": text, "built_in": True}
        for name, text in built_in_kinds.DEFAULT_DESCRIPTIONS.items()
    ]


def test_kinds_are_saved_whole_in_the_given_order_with_the_built_in_ones_first(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    response = save(
        client,
        project["id"],
        [kind("Research", "Look  it\nup."), BUILT_IN[1], kind("design"), BUILT_IN[0]],
    )

    assert response.status_code == 200, response.text
    assert [(k["name"], k["built_in"]) for k in response.json()["kinds"]] == [
        ("technical", True),
        ("human", True),
        ("research", False),
        ("design", False),
    ]
    assert descriptions(client, project["id"])["research"] == "Look it up."
    # What was read can be sent back as it is, and a shorter list removes.
    listed = project_of(client, project["id"])["kinds"]
    assert save(client, project["id"], listed).json()["kinds"] == listed
    assert save(client, project["id"], BUILT_IN).is_success
    assert names(client, project["id"]) == ["technical", "human"]


def test_saving_other_settings_or_null_leaves_the_kinds(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    save(client, project["id"], [*BUILT_IN, kind("design")])

    client.patch(f"/api/projects/{project['id']}", json={"name": "beta", "kinds": None})

    assert names(client, project["id"]) == ["technical", "human", "design"]


def test_two_projects_have_their_own_kinds_and_descriptions(
    client: TestClient, tmp_path: Path
) -> None:
    mine = make_project(client, tmp_path, "mine")
    other = make_project(client, tmp_path, "other")

    save(client, mine["id"], [*BUILT_IN, kind("design", "Mine."), kind("research")])
    save(client, other["id"], [*BUILT_IN, kind("design", "Theirs.")])

    assert names(client, mine["id"]) == ["technical", "human", "design", "research"]
    assert names(client, other["id"]) == ["technical", "human", "design"]
    assert descriptions(client, mine["id"])["design"] == "Mine."
    assert descriptions(client, other["id"])["design"] == "Theirs."


def test_a_built_in_description_is_a_projects_own_and_one_never_changed_follows_the_default(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = make_project(client, tmp_path, "mine")
    other = make_project(client, tmp_path, "other")
    save(client, mine["id"], [kind("technical", "My code."), mine["kinds"][1]])

    for name in ("technical", "human"):
        monkeypatch.setitem(built_in_kinds.DEFAULT_DESCRIPTIONS, name, f"Better {name}.")

    assert descriptions(client, mine["id"]) == {"technical": "My code.", "human": "Better human."}
    assert descriptions(client, other["id"]) == {
        "technical": "Better technical.",
        "human": "Better human.",
    }


@pytest.mark.parametrize(
    "value",
    [
        [],
        [BUILT_IN[0]],
        [BUILT_IN[1], kind("design")],
        [kind("engineering"), BUILT_IN[1]],  # a rename
    ],
)
def test_a_built_in_kind_cannot_be_removed_or_renamed(
    client: TestClient, tmp_path: Path, value: list[dict]
) -> None:
    project = make_project(client, tmp_path)

    response = save(client, project["id"], value)

    assert (response.status_code, response.json()["reason"]) == (409, "kind_built_in")
    assert "removed or renamed" in response.json()["message"]
    assert names(client, project["id"]) == ["technical", "human"]


@pytest.mark.parametrize(
    ("added", "reason"),
    [
        (kind("human"), "kind_name_taken"),
        (kind("Technical"), "kind_name_taken"),
        (kind("triage"), "kind_name_invalid"),
        (kind("untriaged"), "kind_name_invalid"),
        (kind("9lives"), "kind_name_invalid"),
        (kind("has space"), "kind_name_invalid"),
        (kind(""), "kind_name_invalid"),
        (kind("x" * 25), "kind_name_invalid"),
        (kind("design", " "), "kind_description_empty"),
        (kind("design", "x" * 301), "kind_description_too_long"),
    ],
)
def test_an_invalid_list_is_refused_with_the_reason_and_the_place(
    client: TestClient, tmp_path: Path, added: dict, reason: str
) -> None:
    project = make_project(client, tmp_path)

    response = save(client, project["id"], [*BUILT_IN, added])

    body = response.json()
    assert (response.status_code, body["reason"]) == (422, reason)
    assert (body["field"], body["place"]) == ("kinds", 2)
    assert names(client, project["id"]) == ["technical", "human"]


def test_the_longest_name_and_description_are_accepted(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert save(client, project["id"], [*BUILT_IN, kind("a" * 24, "x" * 300)]).is_success


def test_an_agent_may_not_save_kinds(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    response = save(client, project["id"], [*BUILT_IN, kind("design")], headers=AGENT)

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert names(client, project["id"]) == ["technical", "human"]


def test_dropping_a_kind_in_use_is_refused_naming_three_users(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = make_project(client, tmp_path)
    save(client, project["id"], [*BUILT_IN, kind("design")])
    users = ["T-1", "T-2", "T-3", "T-4"]
    monkeypatch.setattr(kinds, "users_of", lambda session, part, name, project: users)

    refused = save(client, project["id"], BUILT_IN)

    assert (refused.status_code, refused.json()["reason"]) == (409, "kind_in_use")
    assert "T-1, T-2, T-3 and 1 more" in refused.json()["message"]
    assert "design" in names(client, project["id"])


@pytest.mark.parametrize("column", ["next", "done"])
@pytest.mark.parametrize("archived", [False, True])
def test_a_kind_is_held_only_by_the_tasks_of_its_own_project(
    client: TestClient, tmp_path: Path, column: str, archived: bool
) -> None:
    a = make_project(client, tmp_path, "a")
    b = make_project(client, tmp_path, "b")
    for project in (a, b):
        save(client, project["id"], [*BUILT_IN, kind("design")])
    task = make_task(client, a["id"])
    assert assess(client, task["id"], "design").is_success
    moved(client, task["id"], column)
    if archived:
        assert client.post(f"/api/projects/{a['id']}/archive").is_success

    from_a = save(client, a["id"], BUILT_IN)
    from_b = save(client, b["id"], BUILT_IN)

    assert (from_a.status_code, from_a.json()["reason"]) == (409, "kind_in_use")
    assert f"T-{task['id']}" in from_a.json()["message"]
    assert from_b.status_code == 200, from_b.text


def test_a_kind_is_held_by_a_track_of_its_own_project_only(
    client: TestClient, tmp_path: Path
) -> None:
    a = make_project(client, tmp_path, "a")
    b = make_project(client, tmp_path, "b")
    for project in (a, b):
        save(client, project["id"], [*BUILT_IN, kind("design")])
    tracks = [HUMAN_RULE, rule("looks", "human", kinds=["design"]), CATCH_ALL]
    assert client.patch(f"/api/projects/{a['id']}", json={"tracks": tracks}).is_success

    from_a = save(client, a["id"], BUILT_IN)

    assert (from_a.status_code, from_a.json()["reason"]) == (409, "kind_in_use")
    assert "the looks Track" in from_a.json()["message"]
    assert save(client, b["id"], BUILT_IN).is_success


def test_kinds_and_tracks_saved_together_are_checked_against_what_the_project_will_have(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    url = f"/api/projects/{project['id']}"
    with_design = [*BUILT_IN, kind("design")]
    naming = [HUMAN_RULE, rule("looks", "human", kinds=["design"]), CATCH_ALL]
    areas = [{"name": "ui", "description": "Pages."}]

    added = client.patch(url, json={"kinds": with_design, "areas": areas, "tracks": naming})
    still_named = client.patch(url, json={"kinds": BUILT_IN, "tracks": naming})
    held = client.patch(url, json={"kinds": BUILT_IN})
    together = client.patch(url, json={"kinds": BUILT_IN, "tracks": [HUMAN_RULE, CATCH_ALL]})

    assert added.status_code == 200, added.text
    assert (still_named.status_code, still_named.json()["reason"]) == (422, "track_value_unknown")
    assert (held.status_code, held.json()["reason"]) == (409, "kind_in_use")
    assert together.status_code == 200, together.text
    assert names(client, project["id"]) == ["technical", "human"]


def test_the_user_cannot_give_a_task_a_kind_only_another_project_has(
    client: TestClient, tmp_path: Path
) -> None:
    mine = make_project(client, tmp_path, "mine")
    other = make_project(client, tmp_path, "other")
    save(client, other["id"], [*BUILT_IN, kind("design")])
    task = make_task(client, mine["id"])

    refused = assess(client, task["id"], "design")

    assert (refused.status_code, refused.json()["reason"]) == (422, "kind_unknown")
    assert refused.json()["message"] == ("mine has no Kind design. Its Kinds are technical, human.")
