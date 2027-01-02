"""`cdeck project show` and `cdeck project draft`, against the real app."""

import json
from pathlib import Path

import pytest
from cdeck_cli_runner import DEFAULT_ENV, CdeckCli
from fastapi.testclient import TestClient
from project_draft_helpers import agent_on, current, make_almanac


@pytest.fixture
def almanac(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    return make_almanac(client, tmp_path, workflows)


@pytest.fixture
def env(client: TestClient, almanac: dict) -> dict[str, str]:
    """The environment of a Session on a Task of the Project."""
    _, task_id = agent_on(client, almanac)
    return {**DEFAULT_ENV, "CDECK_SESSION_TASK": str(task_id)}


def shown(cdeck_cli: CdeckCli, almanac: dict, env: dict) -> dict:
    result = cdeck_cli.group("project", "show", "--json", cwd=almanac["working_dir"], env=env)
    assert (result.code, result.err) == (0, "")
    return result.json()


def draft(cdeck_cli: CdeckCli, almanac: dict, env: dict, lists: object, *more: str):
    path = Path(almanac["working_dir"]) / "lists.json"
    path.write_text(lists if isinstance(lists, str) else json.dumps(lists))
    reason = () if "--reason" in more else ("--reason", "Because.")
    return cdeck_cli.group(
        "project", "draft", "lists.json", *reason, *more, cwd=almanac["working_dir"], env=env
    )


def test_show_json_prints_the_lists_to_edit_and_submit_unchanged(
    cdeck_cli: CdeckCli, client: TestClient, almanac: dict, env: dict
) -> None:
    lists = shown(cdeck_cli, almanac, env)

    assert list(lists) == ["version", "kinds", "areas", "tracks"]
    assert lists == {
        "version": almanac["lists_version"],
        "kinds": almanac["kinds"],
        "areas": almanac["areas"],
        "tracks": almanac["tracks"],
    }
    result = draft(cdeck_cli, almanac, env, lists)
    assert (result.code, result.err) == (0, "")
    assert "nothing changes until the person saves it" in result.out.lower()
    assert "Edit project" in result.out
    assert client.get(f"/api/project-drafts/{almanac['id']}").json()["reason"] == "Because."
    assert current(client, almanac) == almanac


def test_show_in_words(cdeck_cli: CdeckCli, client: TestClient, almanac: dict) -> None:
    narrower = {"name": "narrower", "workflow": "dig", "kinds": ["research"], "areas": ["index"]}
    tracks = [*almanac["tracks"][:-1], narrower, almanac["tracks"][-1]]
    assert client.patch(f"/api/projects/{almanac['id']}", json={"tracks": tracks}).is_success

    result = cdeck_cli.group("project", "show", "--project", "almanac")

    assert (result.code, result.err) == (0, "")
    out = result.out
    assert out.index("technical (built in)") < out.index("research: Covers it.")
    assert out.index("chapters: Covers it.") < out.index("index: Covers it.")
    assert "research: Kind is research -> dig" in out
    assert "narrower: Kind is research, Area is index -> dig" in out
    assert "never match" in out


def test_draft_lists_what_blocks_the_save_and_what_never_matches(
    cdeck_cli: CdeckCli, almanac: dict, env: dict
) -> None:
    lists = shown(cdeck_cli, almanac, env)
    lists["tracks"].insert(2, {"name": "narrower", "workflow": "absent", "kinds": ["research"]})

    result = draft(cdeck_cli, almanac, env, lists)

    assert (result.code, result.err) == (0, "")
    assert "'absent'" in result.out
    assert "narrower" in result.out and "never match" in result.out


def test_what_an_agent_copies_has_the_switch_and_a_draft_that_drops_it_says_so(
    cdeck_cli: CdeckCli, client: TestClient, almanac: dict, env: dict
) -> None:
    tracks = [t | {"start_when_taken_on": t["name"] == "research"} for t in almanac["tracks"]]
    assert client.patch(f"/api/projects/{almanac['id']}", json={"tracks": tracks}).is_success

    words = cdeck_cli.group("project", "show", "--project", "almanac").out
    lists = shown(cdeck_cli, almanac, env)

    assert "research: Kind is research -> dig, starts when taken on\n" in words
    assert words.count("starts when taken on") == 1
    assert [t["start_when_taken_on"] for t in lists["tracks"]] == [False, True, False, False]

    lists["tracks"] = [
        {k: v for k, v in t.items() if k != "start_when_taken_on"} for t in lists["tracks"]
    ]
    lists["tracks"][-1] |= {"workflow": "dig", "start_when_taken_on": True}
    result = draft(cdeck_cli, almanac, env, lists)

    assert (result.code, result.err) == (0, "")
    assert "turns off Start when taken on for: research." in result.out
    assert "turns on Start when taken on for: default." in result.out


def test_an_agent_sees_which_tracks_may_merge_and_which_a_draft_would_change(
    cdeck_cli: CdeckCli, client: TestClient, almanac: dict, env: dict
) -> None:
    tracks = [t | {"merge_without_you": t["name"] == "research"} for t in almanac["tracks"]]
    tracks[-1]["workflow"] = "dig"
    assert client.patch(f"/api/projects/{almanac['id']}", json={"tracks": tracks}).is_success

    words = cdeck_cli.group("project", "show", "--project", "almanac").out
    lists = shown(cdeck_cli, almanac, env)

    assert "research: Kind is research -> dig, may merge without you\n" in words
    assert words.count("may merge without you") == 1
    assert [t["merge_without_you"] for t in lists["tracks"]] == [False, True, False, False]

    lists["tracks"] = [
        {k: v for k, v in t.items() if k != "merge_without_you"} for t in lists["tracks"]
    ]
    lists["tracks"][-1] |= {"merge_without_you": True}
    result = draft(cdeck_cli, almanac, env, lists)

    assert (result.code, result.err) == (0, "")
    assert "turns off May merge without you for: research." in result.out
    assert "turns on May merge without you for: default." in result.out


def test_show_prints_a_priority_that_is_not_normal_and_json_always_has_it(
    cdeck_cli: CdeckCli, client: TestClient, almanac: dict, env: dict
) -> None:
    levels = {"research": "urgent", "default": "low"}
    tracks = [t | {"priority": levels.get(t["name"], t["priority"])} for t in almanac["tracks"]]
    tracks[1]["start_when_taken_on"] = True
    assert client.patch(f"/api/projects/{almanac['id']}", json={"tracks": tracks}).is_success

    words = cdeck_cli.group("project", "show", "--project", "almanac").out
    lists = shown(cdeck_cli, almanac, env)

    assert "research: Kind is research -> dig, Priority Urgent, starts when taken on\n" in words
    assert "default: everything else -> human, Priority Low" in words
    assert words.count("Priority") == 2
    assert [t["priority"] for t in lists["tracks"]] == [None, "urgent", "normal", "low"]


def test_draft_names_the_tracks_whose_priority_it_would_change(
    cdeck_cli: CdeckCli, client: TestClient, almanac: dict, env: dict
) -> None:
    lists = shown(cdeck_cli, almanac, env)
    lists["tracks"][1]["priority"] = "high"
    lists["tracks"][-1]["priority"] = "low"

    words = draft(cdeck_cli, almanac, env, lists)
    as_json = draft(cdeck_cli, almanac, env, lists, "--json")

    assert (words.code, words.err) == (0, "")
    assert "changes the Priority of: research, default." in words.out
    assert as_json.json()["priorities_changed"] == ["research", "default"]
    assert current(client, almanac) == almanac


def test_draft_refuses_a_priority_that_does_not_exist(
    cdeck_cli: CdeckCli, client: TestClient, almanac: dict, env: dict
) -> None:
    lists = shown(cdeck_cli, almanac, env)
    lists["tracks"][1]["priority"] = "soon"

    result = draft(cdeck_cli, almanac, env, lists)

    assert result.code == 1
    assert "soon" in result.err and "urgent, high, normal, low" in result.err
    assert result.err.count("\n") == 1
    assert client.get("/api/project-drafts").json() == []


@pytest.mark.parametrize(
    ("lists", "words"),
    [
        ({"tracks": [{"name": "x", "workflow": "human", "area": ["index"]}]}, "tracks.0.area"),
        ({"area": []}, "area"),
        ({"areas": [], "project_id": 2}, "project_id"),
        ({"areas": [], "reason": "Mine."}, "reason"),
        ("not json", "not JSON"),
        ("[1]", "object"),
    ],
)
def test_a_bad_file_is_one_line_saying_what_is_wrong(
    cdeck_cli: CdeckCli, client: TestClient, almanac: dict, env: dict, lists: object, words: str
) -> None:
    result = draft(cdeck_cli, almanac, env, lists)

    assert result.code == 1
    assert words in result.err
    assert result.err.count("\n") == 1
    assert client.get("/api/project-drafts").json() == []


def test_no_file_and_an_empty_reason_are_refused(
    cdeck_cli: CdeckCli, almanac: dict, env: dict
) -> None:
    missing = cdeck_cli.group(
        "project", "draft", "nothing.json", "--reason", "x", cwd=almanac["working_dir"], env=env
    )
    unsaid = draft(cdeck_cli, almanac, env, {"areas": []}, "--reason", " ")

    assert (missing.code, "nothing.json" in missing.err) == (1, True)
    assert (unsaid.code, "reason" in unsaid.err) == (1, True)


def test_draft_outside_a_session_is_refused(cdeck_cli: CdeckCli, almanac: dict) -> None:
    result = draft(cdeck_cli, almanac, DEFAULT_ENV, {"areas": almanac["areas"]})

    assert result.code == 1
    assert "Session" in result.err
