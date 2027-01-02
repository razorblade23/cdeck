"""A Project's Tracks (ADR-0061): an ordered list of rules, saved whole through the Project API
and checked by routing's validation; and what stops a Kind or an Area being removed while a Task's
Assessment or a rule has it.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import moved
from sqlmodel import Session
from test_projects import make_project
from test_tasks import make_task
from test_track_run import delete_file, version_of
from track_helpers import add_kinds, assess, project_of, rule
from workflow_helpers import minimal

from cdeck.board.models import Project

AGENT = {"X-Cdeck-Author": "agent"}
HUMAN_RULE = rule("human", "human", kinds=["human"])
CATCH_ALL = rule("default", "human")


def save(client: TestClient, project_id: int, tracks: list[dict], **more):
    return client.patch(f"/api/projects/{project_id}", json={"tracks": tracks, **more})


def tracks_of(client: TestClient, project_id: int) -> list[dict]:
    [found] = [p for p in client.get("/api/projects").json() if p["id"] == project_id]
    return found["tracks"]


def a_project(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    for file_id in ("careful", "quick"):
        minimal(workflows, file_id, "mine")
    areas = [{"name": "auth", "description": "Sign-in."}, {"name": "ui", "description": "Pages."}]
    assert client.patch(f"/api/projects/{project['id']}", json={"areas": areas}).is_success
    return project


def test_a_new_project_has_the_fixed_first_rule_and_a_catch_all_that_sends_to_human(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    assert project["tracks"] == [HUMAN_RULE, CATCH_ALL]
    assert project["tracks_never_match"] == []


def test_tracks_are_saved_whole_in_the_given_order_and_read_back(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    first = [
        HUMAN_RULE,
        rule("gated", "careful", areas=["auth"]),
        rule("ui-trivial", "quick", efforts=["trivial"], areas=["ui"]),
        rule("technical-small", "quick", kinds=["technical"], efforts=["trivial", "small"]),
        {**CATCH_ALL, "workflow": "quick"},
    ]

    saved = save(client, project["id"], first)

    assert saved.status_code == 200, saved.text
    expected = first
    assert saved.json()["tracks"] == expected
    assert tracks_of(client, project["id"]) == expected
    reordered = [first[0], first[2], first[1], first[3], first[4]]
    assert [r["name"] for r in save(client, project["id"], reordered).json()["tracks"]] == [
        "human",
        "ui-trivial",
        "gated",
        "technical-small",
        "default",
    ]


def test_saving_other_settings_leaves_the_tracks(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    save(client, project["id"], [HUMAN_RULE, rule("gated", "careful", areas=["auth"]), CATCH_ALL])

    renamed = client.patch(f"/api/projects/{project['id']}", json={"name": "beta"}).json()

    assert [r["name"] for r in renamed["tracks"]] == ["human", "gated", "default"]


@pytest.mark.parametrize(
    ("tracks", "reason"),
    [
        ([CATCH_ALL], "tracks_first_rule"),
        ([rule("human", "careful", kinds=["human"]), CATCH_ALL], "tracks_first_rule"),
        ([HUMAN_RULE], "tracks_first_rule"),
        ([HUMAN_RULE, rule("default", "human", kinds=["technical"])], "tracks_catch_all"),
        ([HUMAN_RULE, rule("gated", "careful", areas=["auth"])], "tracks_catch_all"),
        ([HUMAN_RULE, CATCH_ALL, rule("late", "quick", areas=["ui"])], "tracks_catch_all"),
        ([HUMAN_RULE, rule("g", "careful", kinds=["poetry"]), CATCH_ALL], "track_value_unknown"),
        ([HUMAN_RULE, rule("g", "careful", efforts=["huge"]), CATCH_ALL], "track_value_unknown"),
        ([HUMAN_RULE, rule("g", "careful", areas=["finance"]), CATCH_ALL], "track_value_unknown"),
        ([HUMAN_RULE, rule("g", "careful", areas=[]), CATCH_ALL], "track_part_empty"),
        ([HUMAN_RULE, rule("g", "careful"), CATCH_ALL], "track_no_condition"),
        (
            [
                HUMAN_RULE,
                rule("g", "careful", areas=["ui"]),
                rule("g", "quick", areas=["auth"]),
                CATCH_ALL,
            ],
            "track_name_taken",
        ),
        ([HUMAN_RULE, rule("Not Valid", "careful", areas=["ui"]), CATCH_ALL], "track_name_invalid"),
        ([HUMAN_RULE, rule("triage", "careful", areas=["ui"]), CATCH_ALL], "track_name_invalid"),
    ],
)
def test_a_list_that_cannot_be_a_projects_tracks_is_refused_with_the_reason_and_changes_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, tracks: list[dict], reason: str
) -> None:
    project = a_project(client, tmp_path, workflows)

    refused = save(client, project["id"], tracks)

    assert (refused.status_code, refused.json()["reason"]) == (422, reason)
    assert refused.json()["message"]
    assert tracks_of(client, project["id"]) == [HUMAN_RULE, CATCH_ALL]


def test_a_refusal_about_one_rule_says_its_place_in_the_list(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    good = rule("good", "careful", efforts=["small"])
    bad = rule("Not Valid", "careful", efforts=["large"])

    refused = save(client, project["id"], [HUMAN_RULE, good, bad, CATCH_ALL])
    first_rule = save(client, project["id"], [CATCH_ALL])

    body = refused.json()
    assert (body["reason"], body["field"], body["place"]) == ("track_name_invalid", "tracks", 2)
    assert first_rule.json()["place"] == 0


def test_a_list_with_a_rule_that_has_no_workflow_is_saved_and_a_later_change_saves_too(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    empty = [HUMAN_RULE, rule("large", "", efforts=["large"]), rule("small", "", efforts=["small"])]
    first = [*empty, {**CATCH_ALL, "workflow": ""}]

    assert save(client, project["id"], first).status_code == 200
    assert tracks_of(client, project["id"]) == first

    picked = [*empty[:2], rule("small", "quick", efforts=["small"]), first[-1]]
    saved = save(client, project["id"], picked)

    assert saved.status_code == 200, saved.text
    assert tracks_of(client, project["id"]) == picked


def test_a_track_whose_workflow_is_not_a_workflow_naming_the_project_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    other_dir = tmp_path / "x"
    other_dir.mkdir()
    make_project(client, other_dir, "other")
    minimal(workflows, "elsewhere", "other")

    for file_id in ("elsewhere", "nothing"):
        tracks = [HUMAN_RULE, rule("g", file_id, areas=["ui"]), CATCH_ALL]
        refused = save(client, project["id"], tracks)
        assert (refused.status_code, refused.json()["reason"]) == (422, "track_pick_invalid")


def test_a_rule_that_can_never_match_is_saved_with_a_warning_naming_the_rule_above(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    tracks = [
        HUMAN_RULE,
        rule("every-technical", "quick", kinds=["technical"]),
        rule("small-technical", "careful", kinds=["technical"], efforts=["small"]),
        rule("gated", "careful", areas=["auth"]),
        CATCH_ALL,
    ]

    saved = save(client, project["id"], tracks)

    assert saved.status_code == 200, saved.text
    assert saved.json()["tracks_never_match"] == [{"place": 2, "caught_by": 1}]
    assert client.get("/api/projects").json()[0]["tracks_never_match"] == [
        {"place": 2, "caught_by": 1}
    ]
    fixed = save(client, project["id"], [tracks[0], tracks[2], tracks[1], tracks[3], tracks[4]])
    assert fixed.json()["tracks_never_match"] == []


def test_the_areas_and_the_tracks_that_use_them_can_be_saved_in_one_request(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    areas = [{"name": "finance", "description": "Money."}]

    added = save(
        client,
        project["id"],
        [HUMAN_RULE, rule("money", "careful", areas=["finance"]), CATCH_ALL],
        areas=areas,
    )
    dropped = save(client, project["id"], [HUMAN_RULE, CATCH_ALL], areas=[])

    assert added.status_code == 200, added.text
    assert added.json()["areas"] == areas
    assert dropped.status_code == 200, dropped.text
    assert dropped.json()["areas"] == []


def test_an_area_a_rule_names_cannot_be_dropped_and_the_refusal_names_the_rule(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    save(client, project["id"], [HUMAN_RULE, rule("gated", "careful", areas=["auth"]), CATCH_ALL])

    refused = client.patch(
        f"/api/projects/{project['id']}",
        json={"areas": [{"name": "ui", "description": "Pages."}]},
    )

    assert (refused.status_code, refused.json()["reason"]) == (409, "area_in_use")
    assert "the gated Track" in refused.json()["message"]


def test_an_area_a_tasks_assessment_has_cannot_be_dropped_not_even_in_done(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    assert assess(client, task["id"], areas=["auth"]).is_success
    moved(client, task["id"], "done")

    refused = client.patch(
        f"/api/projects/{project['id']}", json={"areas": [{"name": "ui", "description": "Pages."}]}
    )

    assert (refused.status_code, refused.json()["reason"]) == (409, "area_in_use")
    assert f"T-{task['id']}" in refused.json()["message"]
    assert client.patch(
        f"/api/projects/{project['id']}",
        json={"areas": [{"name": "auth", "description": "Sign-in."}]},
    ).is_success


def test_a_kind_a_tasks_assessment_has_cannot_be_removed_and_one_a_rule_names_either(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    add_kinds(client, project["id"], design="design.", research="research.")
    built_in = project_of(client, project["id"])["kinds"][:2]

    def keeping(*names: str):
        kinds = [*built_in, *({"name": n, "description": f"{n}."} for n in names)]
        return client.patch(f"/api/projects/{project['id']}", json={"kinds": kinds})

    task = make_task(client, project["id"])
    assert assess(client, task["id"], "design", "small").is_success
    save(client, project["id"], [HUMAN_RULE, rule("r", "quick", kinds=["research"]), CATCH_ALL])

    by_task = keeping("research")
    by_rule = keeping("design")

    assert (by_task.status_code, by_task.json()["reason"]) == (409, "kind_in_use")
    assert f"T-{task['id']}" in by_task.json()["message"]
    assert (by_rule.status_code, by_rule.json()["reason"]) == (409, "kind_in_use")
    assert "the r Track" in by_rule.json()["message"]
    client.delete(f"/api/tasks/{task['id']}/assessment")
    save(client, project["id"], [HUMAN_RULE, CATCH_ALL])
    assert keeping().status_code == 200


def test_an_agent_may_not_change_a_projects_tracks_or_a_tasks_assessment(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    task = make_task(client, project["id"])

    for response in (
        client.patch(
            f"/api/projects/{project['id']}",
            json={"tracks": [HUMAN_RULE, CATCH_ALL]},
            headers=AGENT,
        ),
        client.put(
            f"/api/tasks/{task['id']}/assessment",
            json={"kind": "human", "effort": "small"},
            headers=AGENT,
        ),
    ):
        assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")


def test_the_settings_tracks_endpoints_and_the_tracks_left_out_warning_are_gone(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    assert client.get("/api/tracks").status_code == 404
    assert client.post("/api/tracks", json={}).status_code in (404, 405)
    assert client.get(f"/api/projects/{project['id']}/tracks-left-out").status_code == 404


# --- May merge without you (ADR-0088) ---------------------------------------------------------


def ticked(track: dict) -> dict:
    return track | {"merge_without_you": True}


def may_merge(project: dict) -> list[str]:
    return [track["name"] for track in project["tracks"] if track["merge_without_you"]]


def test_rules_saved_without_the_key_may_not_merge_and_leave_the_lists_version(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    gated = rule("gated", "careful", areas=["auth"])
    old = [
        {k: v for k, v in track.items() if k != "merge_without_you"}
        for track in (HUMAN_RULE, gated, CATCH_ALL)
    ]

    before = save(client, project["id"], old).json()
    off = save(client, project["id"], [HUMAN_RULE, gated, CATCH_ALL]).json()
    on = save(client, project["id"], [HUMAN_RULE, ticked(gated), CATCH_ALL]).json()

    assert may_merge(before) == []
    assert off["lists_version"] == before["lists_version"] != on["lists_version"]
    with Session(client.app.state.engine) as db:
        assert "merge_without_you" not in db.get(Project, project["id"]).tracks[0]


def test_a_human_track_can_never_be_ticked_and_becoming_one_unticks_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    gated = ticked(rule("gated", "careful", areas=["auth"]))

    saved = save(client, project["id"], [ticked(HUMAN_RULE), gated, ticked(CATCH_ALL)])

    assert saved.status_code == 200, saved.text
    assert may_merge(saved.json()) == ["gated"]
    turned = save(client, project["id"], [HUMAN_RULE, gated | {"workflow": "human"}, CATCH_ALL])
    assert may_merge(turned.json()) == []
    back = save(client, project["id"], [HUMAN_RULE, gated | {"workflow": "careful"}, CATCH_ALL])
    assert may_merge(back.json()) == ["gated"]  # ticked anew by this list


def test_other_saves_and_a_renamed_or_deleted_workflow_keep_the_ticks(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    gated = ticked(rule("gated", "careful", areas=["auth"]))
    pages = ticked(rule("pages", "quick", areas=["ui"]))
    catch_all = ticked(CATCH_ALL | {"workflow": ""})
    assert save(client, project["id"], [HUMAN_RULE, gated, pages, catch_all]).status_code == 200

    def now() -> list[str]:
        return may_merge(project_of(client, project["id"]))

    assert client.patch(f"/api/projects/{project['id']}", json={"name": "beta"}).is_success
    assert now() == ["gated", "pages", "default"]
    assert save(client, project["id"], [HUMAN_RULE, pages, gated, catch_all]).is_success
    assert now() == ["pages", "gated", "default"]
    assert client.patch(f"/api/projects/{project['id']}", json={"name": "mine"}).is_success
    body = {"new_id": "renamed", "version": version_of(client, "careful")}
    assert client.post("/api/workflow-files/careful/rename", json=body).status_code == 200
    assert delete_file(client, "quick").status_code == 204
    assert now() == ["pages", "gated", "default"]


def test_an_agent_may_not_tick_a_track(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    project = a_project(client, tmp_path, workflows)
    tracks = [HUMAN_RULE, ticked(rule("gated", "careful", areas=["auth"])), CATCH_ALL]

    response = client.patch(
        f"/api/projects/{project['id']}", json={"tracks": tracks}, headers=AGENT
    )

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert may_merge(project_of(client, project["id"])) == []


def test_a_track_is_saved_and_read_with_its_priority_and_one_left_out_is_normal(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    unsaid = rule("ui", "quick", areas=["ui"])
    del unsaid["priority"]
    sent = [
        HUMAN_RULE,
        rule("gated", "careful", areas=["auth"], priority="urgent"),
        unsaid,
        rule("small", "quick", efforts=["small"], priority="low"),
        {**CATCH_ALL, "priority": "high"},
    ]

    saved = save(client, project["id"], sent)

    assert saved.status_code == 200, saved.text
    levels = [None, "urgent", "normal", "low", "high"]
    assert [r["priority"] for r in saved.json()["tracks"]] == levels
    assert [r["priority"] for r in tracks_of(client, project["id"])] == levels


@pytest.mark.parametrize("place", [1, 2])
def test_an_unknown_priority_is_refused_at_its_track(
    client: TestClient, tmp_path: Path, workflows: Path, place: int
) -> None:
    project = a_project(client, tmp_path, workflows)
    tracks = [HUMAN_RULE, rule("gated", "careful", areas=["auth"]), CATCH_ALL]
    tracks[place] = {**tracks[place], "priority": "blocker"}

    refused = save(client, project["id"], tracks)

    body = refused.json()
    assert (refused.status_code, body["reason"]) == (422, "track_priority_unknown")
    assert (body["field"], body["place"]) == ("tracks", place)
    assert "blocker" in body["message"]
    assert tracks_of(client, project["id"]) == [HUMAN_RULE, CATCH_ALL]


@pytest.mark.parametrize("level", ["normal", "high"])
def test_the_fixed_first_track_cannot_be_given_a_priority(
    client: TestClient, tmp_path: Path, level: str
) -> None:
    project = make_project(client, tmp_path)

    refused = save(client, project["id"], [{**HUMAN_RULE, "priority": level}, CATCH_ALL])

    assert (refused.status_code, refused.json()["reason"]) == (422, "tracks_first_rule")
    assert refused.json()["place"] == 0


def test_a_normal_priority_is_not_stored_so_the_lists_version_stays(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project(client, tmp_path, workflows)
    plain = [HUMAN_RULE, rule("gated", "careful", areas=["auth"]), CATCH_ALL]
    for track in plain:
        del track["priority"]
    before = save(client, project["id"], plain).json()["lists_version"]
    said = [HUMAN_RULE, rule("gated", "careful", areas=["auth"]), CATCH_ALL]

    same = save(client, project["id"], said).json()["lists_version"]
    raised = [said[0], {**said[1], "priority": "high"}, said[2]]
    changed = save(client, project["id"], raised).json()["lists_version"]
    back = save(client, project["id"], said).json()["lists_version"]

    assert same == before
    assert changed != before
    assert back == before


def test_a_priority_is_no_condition_in_a_project_laid_out_unlike_cdecks_own(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "bakery")
    for file_id in ("bake", "paint-sign"):
        minimal(workflows, file_id, "bakery")
    add_kinds(client, project["id"], recipe="Breads.", signage="Boards.")
    ovens = [{"name": "ovens", "description": "Heat."}]
    assert client.patch(f"/api/projects/{project['id']}", json={"areas": ovens}).is_success
    task = make_task(client, project["id"])
    assert assess(client, task["id"], "recipe", "large").is_success
    tracks = [
        HUMAN_RULE,
        rule("loaves", "bake", kinds=["recipe"], priority="low"),
        rule("hot-loaves", "bake", kinds=["recipe"], areas=["ovens"], priority="urgent"),
        rule("boards", "paint-sign", kinds=["signage"], priority="high"),
        CATCH_ALL,
    ]

    saved = save(client, project["id"], tracks)

    assert saved.status_code == 200, saved.text
    # Its higher Priority neither lifts it above the rule that catches it, nor hides that.
    assert saved.json()["tracks_never_match"] == [{"place": 2, "caught_by": 1}]
    [pick] = [
        p
        for p in client.get(f"/api/projects/{project['id']}/track-picks").json()
        if p["task_id"] == task["id"]
    ]
    assert pick["workflow_id"] == "bake"
