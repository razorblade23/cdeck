"""`cdeck task` with parents and blockers: create, parent, block, list --parent --ready, show."""

from pathlib import Path

from cdeck_cli_runner import CdeckCli
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import open_and_sync
from intake_helpers import take_on_all
from run_helpers import dispatched
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow


def number(result) -> int:
    assert result.code == 0, result.err
    return int(result.out.strip().removeprefix("T-"))


def create(cdeck_cli: CdeckCli, project: dict, title: str, *args: str) -> int:
    return number(cdeck_cli("create", title, *args, cwd=project["working_dir"]))


def ready(cdeck_cli: CdeckCli, project: dict, *args: str) -> list[int]:
    result = cdeck_cli("list", "--ready", "--json", *args, cwd=project["working_dir"])
    assert result.code == 0, result.err
    return [t["number"] for t in result.json()]


def tasks_in(client: TestClient, project: dict) -> list[dict]:
    return client.get(f"/api/projects/{project['id']}/tasks").json()


def test_create_takes_a_parent_and_any_number_of_blockers(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    parent = create(cdeck_cli, project, "Spec")
    one = create(cdeck_cli, project, "One", "--parent", f"T-{parent}")
    two = create(cdeck_cli, project, "Two", "--parent", f"T-{parent}")

    task = create(
        cdeck_cli,
        project,
        "Three",
        "--parent",
        f"T-{parent}",
        "--blocked-by",
        f"T-{one}",
        "--blocked-by",
        f"T-{two}",
    )

    made = client.get(f"/api/tasks/{task}").json()
    assert made["parent_id"] == parent
    assert [b["id"] for b in made["blocked_by"]] == [one, two]
    assert made["blocked"] is True


def test_a_refused_blocker_creates_nothing(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    parent = create(cdeck_cli, project, "Spec")
    before = len(tasks_in(client, project))

    result = cdeck_cli(
        "create", "Orphan", "--parent", f"T-{parent}", "--blocked-by", f"T-{parent}",
        cwd=project["working_dir"],
    )  # fmt: skip
    missing = cdeck_cli("create", "Orphan", "--blocked-by", "T-99999", cwd=project["working_dir"])
    bad_parent = cdeck_cli("create", "Orphan", "--parent", "T-99999", cwd=project["working_dir"])

    assert [result.code, missing.code, bad_parent.code] == [1, 1, 1]
    assert "above the new Task" in result.err
    assert len(tasks_in(client, project)) == before


def test_a_blocker_of_another_project_creates_nothing(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, tmp_path
) -> None:
    (tmp_path / "other").mkdir()
    other = make_project(client, tmp_path / "other", name="other")
    foreign = make_task(client, other["id"], "elsewhere")
    before = len(tasks_in(client, project))

    result = cdeck_cli(
        "create", "x", "--blocked-by", f"T-{foreign['id']}", cwd=project["working_dir"]
    )

    assert result.code == 1
    assert f"no Task {foreign['number']}" in result.err
    assert len(tasks_in(client, project)) == before


def test_parent_sets_and_removes(cdeck_cli: CdeckCli, client: TestClient, project: dict) -> None:
    cwd = project["working_dir"]
    parent, child = create(cdeck_cli, project, "P"), create(cdeck_cli, project, "C")

    put = cdeck_cli("parent", f"T-{child}", f"T-{parent}", cwd=cwd)
    assert (put.code, put.out) == (0, f"T-{child}: under T-{parent}\n")
    assert client.get(f"/api/tasks/{child}").json()["parent_id"] == parent

    out = cdeck_cli("parent", f"T-{child}", "--remove", cwd=cwd)
    assert (out.code, out.out) == (0, f"T-{child}: no parent\n")
    assert client.get(f"/api/tasks/{child}").json()["parent_id"] is None

    assert cdeck_cli("parent", f"T-{child}", cwd=cwd).code == 1
    assert cdeck_cli("parent", f"T-{child}", f"T-{parent}", "--remove", cwd=cwd).code == 1
    loop = cdeck_cli("parent", f"T-{parent}", f"T-{parent}", cwd=cwd)
    assert loop.code == 1 and "cannot be its parent" in loop.err


def test_block_adds_repeatedly_and_removes(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    cwd = project["working_dir"]
    a, b, c = (create(cdeck_cli, project, name) for name in "abc")

    added = cdeck_cli("block", f"T-{c}", "--by", f"T-{a}", "--by", f"T-{b}", cwd=cwd)
    assert (added.code, added.out) == (0, f"T-{c}: Blocked by T-{a}, T-{b}\n")

    removed = cdeck_cli("block", f"T-{c}", "--by", f"T-{a}", "--remove", cwd=cwd)
    assert (removed.code, removed.out) == (0, f"T-{c}: Blocked by T-{b}\n")

    assert cdeck_cli("block", f"T-{c}", cwd=cwd).code == 1
    self_block = cdeck_cli("block", f"T-{c}", "--by", f"T-{c}", cwd=cwd)
    assert self_block.code == 1 and "itself" in self_block.err


def test_removing_a_blocker_that_would_start_a_queued_run_is_refused_naming_it(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, workflows: Path
) -> None:
    cwd = project["working_dir"]
    a, b = (create(cdeck_cli, project, name) for name in "ab")
    assert cdeck_cli("block", f"T-{b}", "--by", f"T-{a}", cwd=cwd).code == 0
    take_on_all(client)
    write_workflow(
        workflows,
        "go",
        f"version: 1\nprojects: [{project['name']}]\nsteps:\n  - id: ask\n    type: gate\n"
        "    message: Go?\n    answers: [go, no]\n",
    )
    run = dispatched(client, b, "go")

    refused = cdeck_cli("block", f"T-{b}", "--by", f"T-{a}", "--remove", cwd=cwd)

    assert refused.code == 1
    assert f"Run {run['id']} on T-{b}" in refused.err and "on the board" in refused.err


def test_list_by_parent_gives_direct_children_in_the_order_made(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    parent = create(cdeck_cli, project, "Spec")
    kids = [create(cdeck_cli, project, f"k{i}", "--parent", f"T-{parent}") for i in range(3)]
    grandchild = create(cdeck_cli, project, "g", "--parent", f"T-{kids[0]}")
    create(cdeck_cli, project, "stranger")
    take_on_all(client)

    result = cdeck_cli("list", "--parent", f"T-{parent}", cwd=project["working_dir"])

    assert result.code == 0, result.err
    assert [line.split()[0] for line in result.out.splitlines()] == [f"T-{k}" for k in kids]
    assert grandchild not in ready(cdeck_cli, project, "--parent", f"T-{parent}")


def test_hash_numbers_work_for_parent_blockers_and_the_parent_filter(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [linked, other] = open_and_sync(client, github, project, 7, 8)
    cwd = project["working_dir"]

    child = number(cdeck_cli("create", "Child", "--parent", "#7", "--blocked-by", "#8", cwd=cwd))
    assert cdeck_cli("create", "x", "--parent", "#99", cwd=cwd).code == 1
    loose = create(cdeck_cli, project, "Loose")
    assert cdeck_cli("parent", f"T-{loose}", "#7", cwd=cwd).code == 0
    assert cdeck_cli("block", f"T-{loose}", "--by", "#8", cwd=cwd).code == 0

    made = client.get(f"/api/tasks/{child}").json()
    assert (made["parent_id"], [b["id"] for b in made["blocked_by"]]) == (
        linked["id"],
        [other["id"]],
    )
    listed = cdeck_cli("list", "--parent", "#7", "--json", cwd=cwd).json()
    assert [t["number"] for t in listed] == [child, loose]


def test_show_gives_parent_children_blockers_and_what_it_blocks(
    cdeck_cli: CdeckCli, project: dict
) -> None:
    cwd = project["working_dir"]
    parent = create(cdeck_cli, project, "Spec")
    first = create(cdeck_cli, project, "First", "--parent", f"T-{parent}")
    second = create(
        cdeck_cli, project, "Second", "--parent", f"T-{parent}", "--blocked-by", f"T-{first}"
    )
    assert cdeck_cli("finish", f"T-{first}", cwd=cwd).code == 0

    text = cdeck_cli("show", f"T-{second}", cwd=cwd).out
    assert f"Parent: T-{parent} Spec" in text
    assert "Blocked by (all done):" in text
    assert f"  T-{first}  done  First" in text

    top = cdeck_cli("show", f"T-{parent}", cwd=cwd).out
    assert "Child Tasks (1 of 2 done):" in top
    assert f"  T-{first}  done  First" in top
    assert f"  T-{second}  open  Second" in top

    blocks = cdeck_cli("show", f"T-{first}", cwd=cwd).out
    assert f"Blocks:\n  T-{second}  open  Second" in blocks

    data = cdeck_cli("show", f"T-{second}", "--json", cwd=cwd).json()
    assert data["parent_number"] == parent and data["blocked_by"][0]["number"] == first


def test_a_graph_with_two_blockers_is_worked_through_to_the_end(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    cwd = project["working_dir"]
    spec = create(cdeck_cli, project, "Spec")
    p = f"T-{spec}"
    a = create(cdeck_cli, project, "A", "--parent", p)
    b = create(cdeck_cli, project, "B", "--parent", p)
    c = create(
        cdeck_cli, project, "C", "--parent", p, "--blocked-by", f"T-{a}", "--blocked-by", f"T-{b}"
    )
    d = create(cdeck_cli, project, "D", "--parent", p, "--blocked-by", f"T-{c}")  # fmt: skip
    take_on_all(client)

    # The frontier: what can be picked up under the spec, in the order made.
    assert ready(cdeck_cli, project, "--parent", p) == [a, b]
    assert ready(cdeck_cli, project) == [a, b]  # the Parent Task itself holds its work in these

    assert cdeck_cli("finish", f"T-{a}", cwd=cwd).code == 0
    assert ready(cdeck_cli, project, "--parent", p) == [b]  # C still waits on B

    assert cdeck_cli("finish", f"T-{b}", cwd=cwd).code == 0
    assert ready(cdeck_cli, project, "--parent", p) == [c]  # no other step

    assert cdeck_cli("finish", f"T-{c}", cwd=cwd).code == 0
    assert ready(cdeck_cli, project, "--parent", p) == [d]

    refused = cdeck_cli("finish", p, cwd=cwd)
    assert refused.code == 1 and f"T-{d}" in refused.err

    assert cdeck_cli("finish", f"T-{d}", cwd=cwd).code == 0
    assert ready(cdeck_cli, project, "--parent", p) == []
    assert ready(cdeck_cli, project) == [spec]  # its children are all done: it is itself work
    assert cdeck_cli("finish", p, cwd=cwd).code == 0
    assert ready(cdeck_cli, project) == []


def test_ready_leaves_out_a_blocked_task_until_its_blocker_is_done(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    a = create(cdeck_cli, project, "A")
    b = create(cdeck_cli, project, "B", "--blocked-by", f"T-{a}")
    take_on_all(client)

    assert ready(cdeck_cli, project) == [a]
    cdeck_cli("finish", f"T-{a}", cwd=project["working_dir"])
    assert ready(cdeck_cli, project) == [b]


def test_an_open_child_task_is_open_not_later_in_show_and_move(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    parent = create(cdeck_cli, project, "Spec")
    child = create(cdeck_cli, project, "Ticket", "--parent", f"T-{parent}")
    other = create(cdeck_cli, project, "Other", "--blocked-by", f"T-{child}")
    take_on_all(client)

    shown = cdeck_cli("show", f"T-{child}")
    blocks = cdeck_cli("show", f"T-{other}")

    assert "Column: open\n" in shown.out
    assert f"T-{child}  open  Ticket" in blocks.out
    assert "column: later" not in shown.out.lower()
