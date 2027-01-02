"""Categories and Superseded Notes through `cdeck task` (ADR-0084)."""

from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli
from fastapi.testclient import TestClient


@pytest.fixture
def cli(cdeck_cli: CdeckCli, project: dict):
    def run(*argv: str, stdin: str = ""):
        return cdeck_cli(*argv, cwd=project["working_dir"], stdin=stdin)

    return run


def ok(result) -> str:
    assert result.code == 0, result.err
    return result.out


@pytest.fixture
def task(cli) -> str:
    return ok(cli("create", "Do it")).strip()


def ids(client: TestClient, cli, task: str) -> list[int]:
    return [n["id"] for n in cli("show", task, "--json").json()["notes"]]


def user_note(client: TestClient, cli, task: str, text: str = "mine") -> int:
    number = cli("show", task, "--json").json()["number"]
    project_id = client.get("/api/projects").json()[0]["id"]
    found = client.get(f"/api/projects/{project_id}/tasks/by-number/{number}").json()
    return client.post(f"/api/tasks/{found['id']}/notes", json={"text": text}).json()["id"]


def test_note_with_a_category_and_what_it_supersedes(client: TestClient, cli, task: str) -> None:
    ok(cli("note", task, "first"))
    ok(cli("note", task, "second"))
    first, second = ids(client, cli, task)

    ok(
        cli(
            "note",
            task,
            "-",
            "--category",
            "report",
            "--supersedes",
            str(first),
            "--supersedes",
            str(second),
            stdin="third",
        )  # fmt: skip
    )

    old, older, new = cli("show", task, "--json").json()["notes"]
    assert new["category"] == "report"
    assert old["superseded"]["note_id"] == older["superseded"]["note_id"] == new["id"]
    assert "task_id" not in old["superseded"] and old["superseded"]["task_number"]


def test_an_agent_gives_the_category_triage(client: TestClient, cli, task: str) -> None:
    ok(cli("note", task, "a look", "--category", "triage"))
    ok(cli("note", task, "plain"))
    _, plain = ids(client, cli, task)

    ok(cli("mark", str(plain), "--category", "triage"))

    notes = cli("show", task, "--json").json()["notes"]
    assert [n["category"] for n in notes] == ["triage", "triage"]


def test_a_refused_supersedes_adds_nothing(client: TestClient, cli, task: str) -> None:
    mine = user_note(client, cli, task)

    result = cli("note", task, "x", "--supersedes", str(mine))

    assert result.code == 1
    assert result.err.strip() == (
        f"cdeck: An Agent may not mark the user's Note {mine}; only you can."
    )
    assert ids(client, cli, task) == [mine]


@pytest.mark.parametrize("category", ["spec", "brief"])
def test_a_second_spec_or_brief_names_the_old_one(
    client: TestClient, cli, task: str, category: str
) -> None:
    assert "already" not in ok(cli("note", task, "one", "--category", category))
    [first] = ids(client, cli, task)

    out = ok(cli("note", task, "two", "--category", category))

    [_, second] = ids(client, cli, task)
    assert f"already has a current {category}: Note {first}." in out
    assert f"cdeck task mark {first} --superseded-by {second}" in out


def test_the_hint_stays_out_of_the_json_and_knows_your_notes(
    client: TestClient, cli, task: str
) -> None:
    mine = user_note(client, cli, task)
    client.patch(f"/api/notes/{mine}/mark", json={"category": "spec"})

    result = cli("note", task, "two", "--category", "spec", "--json")

    assert result.code == 0, result.err
    assert result.json()["category"] == "spec"
    assert "only the user can mark it" in result.err


@pytest.mark.parametrize(
    "argv", [("--category", "idea"), ("--category", "continuation"), ("--supersedes", "99")]
)
def test_refusals_of_note_are_one_line(client: TestClient, cli, task: str, argv) -> None:
    result = cli("note", task, "x", *argv)

    assert result.code == 1
    assert len(result.err.strip().splitlines()) == 1
    assert ids(client, cli, task) == []


def test_show_and_its_filters(client: TestClient, cli, task: str) -> None:
    ok(cli("note", task, "the old spec", "--category", "spec"))
    ok(cli("note", task, "the new spec", "--category", "spec"))
    ok(cli("note", task, "the brief", "--category", "brief"))
    ok(cli("note", task, "just so"))
    old, new, brief, plain = ids(client, cli, task)
    ok(cli("mark", str(old), "--superseded-by", str(new)))

    shown = ok(cli("show", task))
    assert f"Note {new}, spec, an Agent, " in shown
    assert f"Note {plain}, an Agent, " in shown
    assert f"superseded by Note {new}" in shown
    assert "the new spec" in shown and "just so" in shown
    assert "the old spec" not in shown

    filtered = ok(cli("show", task, "--notes", "spec,plain"))
    assert "the new spec" in filtered and "just so" in filtered
    assert "the brief" not in filtered and f"Note {brief}, brief" in filtered
    as_json = cli("show", task, "--notes", "brief", "--json").json()["notes"]
    assert [n["id"] for n in as_json] == [brief]

    one = ok(cli("show", task, "--note", str(old)))
    assert "the old spec" in one and f"superseded by Note {new}" in one
    assert "the new spec" not in one
    assert cli("show", task, "--note", str(old), "--json").json()["text"] == "the old spec"

    assert cli("show", task, "--note", "999").code == 1
    assert "There is no Category 'idea'" in cli("show", task, "--notes", "idea").err


def test_mark(client: TestClient, cli, task: str) -> None:
    other = ok(cli("create", "Other")).strip()
    ok(cli("note", task, "one"))
    [one] = ids(client, cli, task)

    assert ok(cli("mark", str(one), "--category", "decision")).strip() == (
        f"Note {one}: decision, current"
    )
    assert f"superseded by {other}" in ok(cli("mark", str(one), "--superseded-by", other))
    assert f"superseded by {other}" in ok(cli("show", task))
    assert ok(cli("mark", str(one), "--current", "--category", "plain")).strip() == (
        f"Note {one}: plain, current"
    )
    assert cli("mark", str(one)).code == 1
    refusal = cli("mark", str(one), "--superseded-by", task)
    assert refusal.code == 1
    assert len(refusal.err.strip().splitlines()) == 1


def test_the_export_holds_category_and_mark(
    client: TestClient, cli, task: str, tmp_path: Path
) -> None:
    ok(cli("note", task, "one", "--category", "spec"))
    [one] = ids(client, cli, task)
    ok(cli("note", task, "two", "--supersedes", str(one)))
    [_, two] = ids(client, cli, task)
    ok(cli("export", task, "--to", str(tmp_path / "out")))

    [written] = (tmp_path / "out").iterdir()
    text = written.read_text(encoding="utf-8")
    assert f"### Note {one}, spec, an Agent, " in text
    assert f"superseded by Note {two}" in text
