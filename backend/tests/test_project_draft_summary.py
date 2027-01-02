"""What a Draft of a Project's Kinds, Areas and Tracks would change, as the summary says it."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import moved
from project_draft_helpers import (
    CATCH_ALL,
    HUMAN_RULE,
    INDEXING,
    RESEARCH,
    current,
    kind,
    make_almanac,
    submitted,
    summary_of,
)
from run_helpers import dispatched
from test_projects import make_project
from test_tasks import make_task
from track_helpers import assess, rule
from workflow_helpers import minimal

NOTHING = {"added": [], "removed": [], "changed": [], "moved": []}


@pytest.fixture
def almanac(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    return make_almanac(client, tmp_path, workflows)


def switches_of(holder: dict) -> set[str]:
    return {track["name"] for track in holder["tracks"] if track["start_when_taken_on"]}


def waiting(client: TestClient, project: dict, title: str, **assessment) -> int:
    task = make_task(client, project["id"], title)
    response = assess(client, task["id"], **assessment)
    assert response.status_code == 200, response.text
    return task["id"]


def test_the_same_lists_change_nothing(client: TestClient, almanac: dict) -> None:
    submitted(client, almanac, tracks=almanac["tracks"])

    assert summary_of(client, almanac) == {
        "kinds": NOTHING,
        "areas": NOTHING,
        "tracks": NOTHING,
        "blocks_save": [],
        "never_match": [],
        "moves": [],
        "stale": False,
        "starts_on": [],
        "starts_off": [],
        "merges_on": [],
        "merges_off": [],
        "priorities_changed": [],
    }


def test_each_list_says_what_is_added_removed_and_changed(
    client: TestClient, almanac: dict
) -> None:
    kinds = [k for k in almanac["kinds"] if k["name"] != "copyedit"]
    kinds[0] = {**kinds[0], "description": "Typesetting."}
    submitted(
        client,
        almanac,
        kinds=[*kinds, kind("proof")],
        areas=[kind("chapters", "The text."), kind("maps"), kind("index")],
        tracks=[
            HUMAN_RULE,
            rule("indexing", "dig", areas=["index"]),
            rule("maps", "human", areas=["maps"]),
            rule("default", "dig"),
        ],
    )

    found = summary_of(client, almanac)

    assert found["kinds"] == NOTHING | {
        "added": ["proof"],
        "removed": ["copyedit"],
        "changed": ["technical"],
    }
    assert found["areas"] == NOTHING | {"added": ["maps"], "changed": ["chapters"]}
    assert found["tracks"] == NOTHING | {
        "added": ["maps"],
        "removed": ["research"],
        "changed": ["indexing", "default"],
    }


def test_moved_is_the_fewest_entries_that_explain_the_new_order(
    client: TestClient, almanac: dict
) -> None:
    areas = [kind(n) for n in ("a", "b", "c", "d")]
    response = client.patch(
        f"/api/projects/{almanac['id']}",
        json={"areas": [*almanac["areas"], *areas]},
    )
    assert response.status_code == 200, response.text
    current = response.json()["areas"]
    last_first = [current[-1], *current[:-1]]

    submitted(client, almanac, areas=last_first)

    assert summary_of(client, almanac)["areas"] == NOTHING | {"moved": ["d"]}


def test_a_reorder_of_two_tracks_lists_each_waiting_task_it_moves(
    client: TestClient, almanac: dict
) -> None:
    first = waiting(client, almanac, "Index the sources", kind="research", areas=["index"])
    waiting(client, almanac, "Read the sources", kind="research")
    second = waiting(client, almanac, "Index the maps", kind="research", areas=["index"])
    make_task(client, almanac["id"], "Untriaged")
    done = waiting(client, almanac, "Indexed", kind="research", areas=["index"])
    moved(client, done, "done")
    running = waiting(client, almanac, "Indexing now", kind="research", areas=["index"])
    dispatched(client, running, "dig")

    submitted(client, almanac, tracks=[HUMAN_RULE, INDEXING, RESEARCH, CATCH_ALL])
    found = summary_of(client, almanac)

    assert len(found["tracks"]["moved"]) == 1
    assert found["moves"] == [
        {
            "task_id": task_id,
            "task_number": task_id,
            "title": title,
            "from_track": "research",
            "from_workflow": "dig",
            "to_track": "indexing",
            "to_workflow": "human",
        }
        for task_id, title in ((first, "Index the sources"), (second, "Index the maps"))
    ]


def test_a_new_workflow_for_the_same_track_moves_the_task(
    client: TestClient, almanac: dict
) -> None:
    task = waiting(client, almanac, "Read", kind="research")

    submitted(
        client,
        almanac,
        tracks=[HUMAN_RULE, rule("research", "human", kinds=["research"]), CATCH_ALL],
    )

    [move] = summary_of(client, almanac)["moves"]
    assert (move["task_id"], move["from_workflow"], move["to_workflow"]) == (task, "dig", "human")


def test_a_track_that_can_never_match_is_said(client: TestClient, almanac: dict) -> None:
    narrower = rule("narrower", "human", kinds=["research"], areas=["index"])

    submitted(client, almanac, tracks=[HUMAN_RULE, RESEARCH, narrower, CATCH_ALL])

    assert summary_of(client, almanac)["never_match"] == [{"place": 2, "caught_by": 1}]


def test_every_refusal_of_a_save_is_listed(client: TestClient, almanac: dict) -> None:
    task = waiting(client, almanac, "Proofs", kind="copyedit", areas=["chapters"])
    kinds = [k for k in almanac["kinds"] if k["name"] != "copyedit"]
    areas = [a for a in almanac["areas"] if a["name"] != "chapters"]
    tracks = [
        HUMAN_RULE,
        rule("a", "absent", kinds=["research"]),
        rule("b", "gone", areas=["index"]),
        CATCH_ALL,
    ]

    body = submitted(client, almanac, kinds=kinds, areas=areas, tracks=tracks)
    found = summary_of(client, almanac)["blocks_save"]

    assert len(found) == 4
    assert "'absent'" in found[0] and "'gone'" in found[1]
    assert found[2].startswith("Can't remove the copyedit Kind: ") and f"T-{task}" in found[2]
    assert found[3].startswith("Can't remove the chapters Area: ") and f"T-{task}" in found[3]
    saved = client.patch(
        f"/api/projects/{almanac['id']}",
        json={name: body[name] for name in ("kinds", "areas", "tracks")},
    )
    assert saved.json()["message"] == found[0]


def test_a_kind_used_only_by_a_track_the_draft_removes_does_not_block(
    client: TestClient, almanac: dict
) -> None:
    kinds = [k for k in almanac["kinds"] if k["name"] != "research"]
    body = submitted(client, almanac, kinds=kinds, tracks=[HUMAN_RULE, INDEXING, CATCH_ALL])

    assert summary_of(client, almanac)["blocks_save"] == []
    saved = client.patch(
        f"/api/projects/{almanac['id']}",
        json={name: body[name] for name in ("kinds", "areas", "tracks")},
    )
    assert saved.status_code == 200, saved.text


def test_a_workflow_that_does_not_name_the_project_blocks(
    client: TestClient, almanac: dict, workflows: Path, tmp_path: Path
) -> None:
    (tmp_path / "other").mkdir()
    make_project(client, tmp_path / "other", "other")
    minimal(workflows, "theirs", "other")

    submitted(client, almanac, tracks=[HUMAN_RULE, rule("x", "theirs", areas=["index"]), CATCH_ALL])

    [blocking] = summary_of(client, almanac)["blocks_save"]
    assert "'theirs'" in blocking


def switched(tracks: list[dict], *on: str) -> list[dict]:
    """The Tracks as a Draft that sets Start when taken on for those named alone lists them."""
    return [
        {k: v for k, v in track.items() if k != "start_when_taken_on"}
        | ({"start_when_taken_on": True} if track["name"] in on else {})
        for track in tracks
    ]


def test_a_draft_says_which_tracks_it_switches_on_and_changes_nothing_until_saved(
    client: TestClient, almanac: dict
) -> None:
    maps = rule("maps", "dig", areas=["chapters"])
    proposed = switched([*almanac["tracks"][:-1], maps, almanac["tracks"][-1]], "research", "maps")

    stored = submitted(client, almanac, tracks=proposed)

    assert switches_of(stored) == {"research", "maps"}
    found = summary_of(client, almanac)
    assert (found["starts_on"], found["starts_off"]) == (["research", "maps"], [])
    assert found["tracks"]["changed"] == ["research"]
    assert switches_of(current(client, almanac)) == set()

    saved = client.patch(f"/api/projects/{almanac['id']}", json={"tracks": stored["tracks"]})

    assert saved.status_code == 200, saved.text
    assert switches_of(saved.json()) == {"research", "maps"}


def test_a_draft_that_leaves_the_switch_out_turns_it_off_and_says_so(
    client: TestClient, almanac: dict
) -> None:
    tracks = switched(almanac["tracks"], "research", "default")
    tracks[-1]["workflow"] = "dig"
    assert (
        client.patch(f"/api/projects/{almanac['id']}", json={"tracks": tracks}).status_code == 200
    )

    submitted(client, almanac, tracks=switched(tracks))

    found = summary_of(client, almanac)
    assert (found["starts_on"], found["starts_off"]) == ([], ["research", "default"])


def test_a_draft_of_other_lists_keeps_the_switch(client: TestClient, almanac: dict) -> None:
    tracks = switched(almanac["tracks"], "research")
    assert (
        client.patch(f"/api/projects/{almanac['id']}", json={"tracks": tracks}).status_code == 200
    )

    submitted(client, almanac, areas=[*almanac["areas"], kind("maps")])

    found = summary_of(client, almanac)
    assert (found["starts_on"], found["starts_off"]) == ([], [])


def test_a_track_that_becomes_human_is_switched_off(client: TestClient, almanac: dict) -> None:
    tracks = switched(almanac["tracks"], "research")
    assert (
        client.patch(f"/api/projects/{almanac['id']}", json={"tracks": tracks}).status_code == 200
    )
    tracks[1]["workflow"] = "human"

    submitted(client, almanac, tracks=tracks)

    assert summary_of(client, almanac)["starts_off"] == ["research"]


def test_a_draft_names_each_track_it_would_let_merge_or_no_longer(
    client: TestClient, almanac: dict
) -> None:
    human, research, index, catch_all = almanac["tracks"]
    saved = [human, research | {"merge_without_you": True}, index, catch_all]
    assert client.patch(f"/api/projects/{almanac['id']}", json={"tracks": saved}).status_code == 200

    # `research` left without the key, as a Draft may, and `index` with it on.
    without = {k: v for k, v in research.items() if k != "merge_without_you"}
    indexing = index | {"workflow": "dig", "merge_without_you": True}
    proposed = [human, without, indexing, catch_all]
    submitted(client, almanac, tracks=proposed)

    found = summary_of(client, almanac)
    assert (found["merges_on"], found["merges_off"]) == ([index["name"]], ["research"])
    assert [t["merge_without_you"] for t in current(client, almanac)["tracks"]] == [
        False,
        True,
        False,
        False,
    ]


def ranked(tracks: list[dict], **levels: str) -> list[dict]:
    return [t | {"priority": levels.get(t["name"], t["priority"])} for t in tracks]


def save_tracks(client: TestClient, project: dict, tracks: list[dict]) -> dict:
    response = client.patch(f"/api/projects/{project['id']}", json={"tracks": tracks})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_draft_names_the_tracks_whose_priority_it_would_change(
    client: TestClient, almanac: dict
) -> None:
    saved = save_tracks(client, almanac, ranked(almanac["tracks"], indexing="low"))
    maps = rule("maps", "dig", areas=["chapters"], priority="high")
    human, research, indexing, default = saved["tracks"]
    unsaid = {k: v for k, v in indexing.items() if k != "priority"}
    proposed = [human, research | {"priority": "urgent"}, unsaid, maps, default]

    submitted(client, saved, tracks=proposed)

    found = summary_of(client, saved)
    assert found["priorities_changed"] == ["research", "indexing", "maps"]
    assert found["tracks"]["changed"] == ["research", "indexing"]
    assert current(client, almanac) == saved


def test_a_draft_without_priorities_against_a_project_with_none_is_not_stale_and_changes_none(
    client: TestClient, almanac: dict
) -> None:
    unsaid = [{k: v for k, v in t.items() if k != "priority"} for t in almanac["tracks"]]

    submitted(client, almanac, tracks=unsaid, version=almanac["lists_version"])

    found = summary_of(client, almanac)
    assert (found["stale"], found["tracks"], found["priorities_changed"]) == (False, NOTHING, [])


def test_a_draft_of_other_lists_keeps_the_priorities(client: TestClient, almanac: dict) -> None:
    saved = save_tracks(client, almanac, ranked(almanac["tracks"], research="high"))

    submitted(client, saved, areas=[*saved["areas"], kind("maps")])

    assert summary_of(client, saved)["priorities_changed"] == []
