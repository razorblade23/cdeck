"""`T-42` in `cdeck task` and `cdeck run` is the number of a Task of a Project, never an id
(T-1014). Every Task here has the id of another as its number, in a Project whose directory holds
only prose.
"""

import json
from pathlib import Path

import pytest
import yaml
from cdeck_cli_runner import DEFAULT_ENV, CdeckCli
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session
from task_numbers import rotate_numbers
from test_projects import make_project
from test_task_numbers import add_blocker, add_run
from test_tasks import make_task

from cdeck.workflows.models import Step


@pytest.fixture
def almanac(client: TestClient, tmp_path: Path) -> dict:
    folder = tmp_path / "almanac"
    (folder / "chapters").mkdir(parents=True)
    return make_project(client, folder, "almanac")


@pytest.fixture
def tasks(client: TestClient, almanac: dict) -> dict[str, dict]:
    """Four Tasks by name, with their numbers: `tides` is under `book`, which `moon` is under
    too, and `tides` is Blocked by `moon`.
    """
    book = make_task(client, almanac["id"], "Book")
    tides = make_task(client, almanac["id"], "Tides", parent_id=book["id"])
    moon = make_task(client, almanac["id"], "Moon", parent_id=book["id"])
    make_task(client, almanac["id"], "Stars")
    add_blocker(client, tides["id"], moon["id"])
    rotate_numbers(client, almanac["id"])
    found = {}
    for task in client.get(f"/api/projects/{almanac['id']}/tasks").json():
        found[task["title"].lower()] = task
    return found


def name(task: dict) -> str:
    return f"T-{task['number']}"


def other_with_id(tasks: dict, number: int) -> dict:
    """The Task whose id is `number`, which `T-<number>` must never mean."""
    return next(task for task in tasks.values() if task["id"] == number)


def read(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def assert_no_ids(value: object) -> None:
    """No key of the output holds a Task id, at any depth."""
    if isinstance(value, list):
        for item in value:
            assert_no_ids(item)
    if not isinstance(value, dict):
        return
    for key, item in value.items():
        assert not key.endswith(("task_id", "parent_id", "blocker_id")), key
        assert key not in ("ancestor_ids", "blocked_child_ids", "freed_by_wontfix"), key
        assert_no_ids(item)


def assert_tasks_have_no_id(task: dict) -> None:
    assert_no_ids(task)
    named = [task, *task["ancestors"], *task["children"], *task["blocked_by"], *task["blocks"]]
    for other in named:
        assert "id" not in other
        assert "number" in other


def test_show_finds_by_number_and_names_every_task_by_number(
    cdeck_cli: CdeckCli, tasks: dict
) -> None:
    book, tides, moon = tasks["book"], tasks["tides"], tasks["moon"]
    other = other_with_id(tasks, tides["number"])

    shown = cdeck_cli("show", name(tides), "-p", "almanac")

    assert shown.code == 0, shown.err
    assert shown.out.startswith(f"{name(tides)}: Tides\n")
    assert other["title"] != "Tides"
    assert f"Parent: {name(book)} Book" in shown.out
    assert f"  {name(moon)}  open  Moon" in shown.out
    assert f"  {name(tides)}  open  Tides" in cdeck_cli("show", name(moon), "-p", "almanac").out
    assert f"  {name(moon)}  open  Moon" in cdeck_cli("show", name(book), "-p", "almanac").out


def test_show_and_list_as_json_hold_no_task_id(cdeck_cli: CdeckCli, tasks: dict) -> None:
    tides = tasks["tides"]
    cdeck_cli("note", name(tides), "high water", "-p", "almanac")

    shown = cdeck_cli("show", name(tides), "-p", "almanac", "--json").json()
    listed = cdeck_cli("list", "-p", "almanac", "--json").json()

    assert_tasks_have_no_id(shown)
    assert shown["number"] == tides["number"]
    assert shown["parent_number"] == tasks["book"]["number"]
    assert [n["task_number"] for n in shown["notes"]] == [tides["number"]]
    assert "task_id" not in shown["notes"][0]
    assert sorted(t["number"] for t in listed) == sorted(t["number"] for t in tasks.values())
    for task in listed:
        assert_tasks_have_no_id(task)


def test_list_names_by_number_and_takes_a_parent_by_number(
    cdeck_cli: CdeckCli, tasks: dict
) -> None:
    listed = cdeck_cli("list", "-p", "almanac", "--parent", name(tasks["book"]))

    assert listed.code == 0, listed.err
    assert [line.split()[0] for line in listed.out.splitlines()] == [
        name(tasks["tides"]),
        name(tasks["moon"]),
    ]


def test_edit_label_move_and_note_change_only_the_numbered_task(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict
) -> None:
    stars = tasks["stars"]
    other = other_with_id(tasks, stars["number"])
    before = read(client, other)

    for argv, said in (
        (("edit", name(stars), "--title", "Comets"), name(stars)),
        (("label", name(stars), "sky"), f"{name(stars)}: sky"),
        (("move", name(stars), "next"), f"{name(stars)}: next"),
        (("note", name(stars), "seen"), f"{name(stars)}: Note "),
    ):
        result = cdeck_cli(*argv, "-p", "almanac")
        assert result.code == 0, result.err
        assert result.out.startswith(said), result.out

    changed = read(client, stars)
    assert (changed["title"], changed["column"]) == ("Comets", "next")
    assert read(client, other) == before
    assert client.get(f"/api/tasks/{other['id']}/notes").json() == []


@pytest.mark.parametrize(
    "argv",
    [
        ("edit", "--title", "New"),
        ("label", "sky"),
        ("move", "next"),
        ("finish",),
    ],
)
def test_a_changed_task_as_json_holds_no_id(
    cdeck_cli: CdeckCli, tasks: dict, argv: tuple[str, ...]
) -> None:
    verb, *rest = argv

    result = cdeck_cli(verb, name(tasks["stars"]), *rest, "-p", "almanac", "--json")

    assert result.code == 0, result.err
    assert result.json()["number"] == tasks["stars"]["number"]
    assert_tasks_have_no_id(result.json())


def test_finish_finishes_the_numbered_task(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict
) -> None:
    stars = tasks["stars"]

    result = cdeck_cli("finish", name(stars), "-p", "almanac")

    assert result.out == f"{name(stars)}: done\n"
    assert read(client, stars)["column"] == "done"
    assert read(client, other_with_id(tasks, stars["number"]))["column"] != "done"


def test_create_takes_parent_and_blockers_by_number(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict
) -> None:
    book, stars = tasks["book"], tasks["stars"]

    made = cdeck_cli(
        "create",
        "Eclipses",
        "--parent",
        name(book),
        "--blocked-by",
        name(stars),
        "-p",
        "almanac",
        "--json",
    )

    assert made.code == 0, made.err
    task = made.json()
    assert_tasks_have_no_id(task)
    assert task["parent_number"] == book["number"]
    assert [b["number"] for b in task["blocked_by"]] == [stars["number"]]


def test_parent_and_block_take_and_print_numbers(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict
) -> None:
    book, stars, moon = tasks["book"], tasks["stars"], tasks["moon"]

    under = cdeck_cli("parent", name(stars), name(book), "-p", "almanac")
    blocked = cdeck_cli("block", name(stars), "--by", name(moon), "-p", "almanac")

    assert under.out == f"{name(stars)}: under {name(book)}\n", under.err
    assert blocked.out == f"{name(stars)}: Blocked by {name(moon)}\n", blocked.err
    assert read(client, stars)["parent_id"] == book["id"]
    assert [b["id"] for b in read(client, stars)["blocked_by"]] == [moon["id"]]
    for argv in (
        ("parent", name(stars), "--remove"),
        ("block", name(stars), "--by", name(moon), "--remove"),
    ):
        result = cdeck_cli(*argv, "-p", "almanac", "--json")
        assert result.code == 0, result.err
        assert_tasks_have_no_id(result.json())


def test_refusals_name_tasks_by_number(cdeck_cli: CdeckCli, tasks: dict) -> None:
    tides, moon, book = tasks["tides"], tasks["moon"], tasks["book"]

    loop = cdeck_cli("block", name(moon), "--by", name(tides), "-p", "almanac")
    itself = cdeck_cli("block", name(moon), "--by", name(moon), "-p", "almanac")
    under = cdeck_cli("parent", name(book), name(book), "-p", "almanac")
    unfinished = cdeck_cli("finish", name(book), "-p", "almanac")

    assert f"{name(moon)}" in loop.err and f"{name(tides)}" in loop.err, loop.err
    assert itself.err == f"cdeck: {name(moon)} cannot be Blocked by itself.\n"
    assert f"{name(book)} is {name(book)} or lies under it" in under.err
    assert f"{name(book)} has open Child Tasks ({name(tides)}, {name(moon)})" in unfinished.err


def test_a_claim_is_made_and_named_by_number(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict, session_host: FakeSessionHost
) -> None:
    holder, held = tasks["book"], tasks["stars"]
    session_host.open(holder["id"])
    session_host.open(tasks["moon"]["id"])

    def as_session(task: dict) -> dict:
        return {**DEFAULT_ENV, "CDECK_SESSION_TASK": str(task["id"])}

    claimed = cdeck_cli("claim", name(held), "-p", "almanac", env=as_session(holder))
    shown = cdeck_cli("show", name(held), "-p", "almanac")
    json_shown = cdeck_cli("show", name(held), "-p", "almanac", "--json").json()
    refused = cdeck_cli("claim", name(held), "-p", "almanac", env=as_session(tasks["moon"]))
    released = cdeck_cli(
        "claim", name(held), "--release", "-p", "almanac", "--json", env=as_session(holder)
    )

    assert claimed.out == f"{name(held)}: Claimed\n", claimed.err
    assert f"Claimed by: the Session on {name(holder)}" in shown.out
    assert json_shown["claim"]["holder_task_number"] == holder["number"]
    assert_no_ids(json_shown)
    assert f"{name(held)} is Claimed by the Session on {name(holder)} Book." in refused.err
    assert released.code == 0, released.err
    assert_tasks_have_no_id(released.json())


def test_without_a_project_nothing_is_read_or_changed(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict, tmp_path: Path
) -> None:
    stars = tasks["stars"]
    before = [read(client, task) for task in tasks.values()]

    for argv in (
        ("show", name(stars)),
        ("finish", name(stars)),
        ("block", name(stars), "--by", name(tasks["moon"])),
    ):
        result = cdeck_cli(*argv, cwd=tmp_path)
        assert result.code == 1
        assert result.err.count("\n") == 1
        assert "--project" in result.err
    ran = cdeck_cli.run("show", name(stars), cwd=tmp_path)

    assert ran.code == 1 and "--project" in ran.err
    assert [read(client, task) for task in tasks.values()] == before


def test_the_project_of_the_directory_is_read(cdeck_cli: CdeckCli, tasks: dict) -> None:
    folder = cdeck_cli._default_cwd / "almanac" / "chapters"

    shown = cdeck_cli("show", name(tasks["stars"]), cwd=folder)

    assert shown.out.startswith(f"{name(tasks['stars'])}: Stars\n"), shown.err


def test_a_number_of_no_task_of_the_project_is_not_found(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict, tmp_path: Path
) -> None:
    other = make_project(client, tmp_path, "gazette")
    theirs = make_task(client, other["id"], "Theirs")
    with client.app.state.engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE task SET number = number + 900 WHERE project_id = ?",
            (tasks["stars"]["project_id"],),
        )

    # The id of a Task of this Project, and the number of one of another.
    for number in (tasks["stars"]["id"], theirs["number"]):
        result = cdeck_cli("finish", f"T-{number}", "-p", "almanac")
        assert result.code == 1, result.out
        assert f"no Task {number}" in result.err
    assert read(client, tasks["stars"])["column"] != "done"
    assert read(client, theirs)["column"] != "done"


def test_runs_are_found_and_named_by_task_number(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict
) -> None:
    tides = tasks["tides"]
    other = other_with_id(tasks, tides["number"])
    run_id = add_run(client, tides["id"], state="failed")
    other_run = add_run(client, other["id"], state="completed")
    with Session(client.app.state.engine) as db:
        db.add(
            Step(
                run_id=run_id,
                key="split",
                position=0,
                type="task",
                state="succeeded",
                output={"items": [{"index": 0, "task_id": tides["id"]}]},
            )
        )
        db.commit()

    listed = cdeck_cli.run("list", name(tides), "-p", "almanac")
    every = cdeck_cli.run("list", "-p", "almanac")
    shown = cdeck_cli.run("show", name(tides), "-p", "almanac")
    output = cdeck_cli.run("show", name(tides), "-p", "almanac", "--output", "split")
    as_json = cdeck_cli.run("show", name(tides), "-p", "almanac", "--json").json()
    of_task = cdeck_cli.run("list", name(tides), "-p", "almanac", "--json").json()
    of_project = cdeck_cli.run("list", "-p", "almanac", "--json").json()

    assert listed.out.startswith(f"R-{run_id}  {name(tides)}  "), listed.err
    assert f"R-{other_run}" not in listed.out
    assert f"R-{run_id}  {name(tides)}  " in every.out
    assert shown.out.startswith(f"R-{run_id}: {name(tides)} Draw the map\n")
    assert json.loads(output.out) == {"items": [{"index": 0, "task_number": tides["number"]}]}
    for found in (as_json, of_task, of_project):
        assert_no_ids(found)
    assert as_json["task_number"] == tides["number"]
    assert as_json["steps"][0]["output"]["items"][0]["task_number"] == tides["number"]


def test_export_writes_numbers(cdeck_cli: CdeckCli, tasks: dict, tmp_path: Path) -> None:
    tides, moon, book = tasks["tides"], tasks["moon"], tasks["book"]
    out = tmp_path / "out"

    result = cdeck_cli("export", name(tides), "--to", str(out), "-p", "almanac", "--json")

    assert result.json()["written"] == [name(tides)], result.err
    [path] = out.iterdir()
    assert path.name == f"{name(tides)}-tides.md"
    text = path.read_text()
    front = yaml.safe_load(text.split("---\n")[1])
    assert f"# written by cdeck task export: {name(tides)}\n" in text
    assert f"# {name(tides)} Tides" in text
    assert (front["number"], front["parent"]) == (tides["number"], book["number"])
    assert front["blocked_by"] == [moon["number"]]


def test_export_replaces_its_own_earlier_file_and_no_other_tasks(
    client: TestClient, cdeck_cli: CdeckCli, tasks: dict, tmp_path: Path
) -> None:
    stars = tasks["stars"]
    out = tmp_path / "out"
    argv = ("export", name(stars), "--to", str(out), "-p", "almanac")
    assert cdeck_cli(*argv).code == 0
    [path] = out.iterdir()
    # A Task with this number that was made at another time, as one of another Project is.
    theirs = path.read_text().replace('created_at: "', 'created_at: "1999-')
    elsewhere = out / f"{name(stars)}-elsewhere.md"
    elsewhere.write_text(theirs)

    cdeck_cli("edit", name(stars), "--title", "Comets", "-p", "almanac")
    assert cdeck_cli(*argv).code == 0

    assert sorted(p.name for p in out.iterdir()) == sorted(
        [f"{name(stars)}-comets.md", elsewhere.name]
    )
    (out / f"{name(stars)}-comets.md").write_text(theirs)
    refused = cdeck_cli(*argv)
    assert refused.code == 1 and "left alone" in refused.err
    assert (out / f"{name(stars)}-comets.md").read_text() == theirs
