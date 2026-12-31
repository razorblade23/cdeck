"""`cdeck task export`: Tasks as Markdown files, and never over a file cdeck did not write."""

import os
from pathlib import Path

import yaml
from cdeck_cli_runner import CdeckCli
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import open_and_sync
from intake_helpers import take_on_all


def make(cdeck_cli: CdeckCli, project: dict, title: str, *args: str) -> str:
    result = cdeck_cli("create", title, *args, cwd=project["working_dir"])
    assert result.code == 0, result.err
    return result.out.strip()


def export(cdeck_cli: CdeckCli, project: dict, *args: str):
    return cdeck_cli("export", *args, cwd=project["working_dir"])


def parsed(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    head, _, body = text.removeprefix("---\n").partition("\n---\n")
    return yaml.safe_load(head), body


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_one_task_has_everything_in_its_file(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, tmp_path: Path
) -> None:
    parent = make(cdeck_cli, project, "Spec")
    blocker = make(cdeck_cli, project, "First")
    task = make(
        cdeck_cli, project, "Do the thing", "--body", "The text\n\nmore", "--label", "bug",
        "--parent", parent, "--blocked-by", blocker,
    )  # fmt: skip
    cdeck_cli("note", task, "a note", cwd=project["working_dir"])
    take_on_all(client)
    out = tmp_path / "out"

    result = export(cdeck_cli, project, task, "--to", str(out))

    assert result.code == 0, result.err
    assert names(out) == [f"{task}-do-the-thing.md"]
    front, body = parsed(out / f"{task}-do-the-thing.md")
    number = int(task.removeprefix("T-"))
    assert front["number"] == number
    assert front["title"] == "Do the thing"
    assert front["column"] == "later"
    assert front["labels"] == [{"name": "bug", "set_by": "agent"}]
    assert front["parent"] == int(parent.removeprefix("T-"))
    assert front["blocked_by"] == [int(blocker.removeprefix("T-"))]
    assert front["issue"] is None
    assert front["created_at"] and front["finished_at"] is None
    assert "The text\n\nmore" in body
    assert body.index("The text") < body.index("## Notes") < body.index("a note")
    assert "an Agent," in body


def test_the_assessment_and_the_track_are_in_the_front_matter(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, tmp_path: Path
) -> None:
    triaged, untriaged = make(cdeck_cli, project, "Triaged"), make(cdeck_cli, project, "Not yet")
    area = {"name": "ui", "description": "Pages."}
    client.patch(f"/api/projects/{project['id']}", json={"areas": [area]})
    body = {"kind": "technical", "effort": "large", "areas": ["ui"]}
    client.put(f"/api/tasks/{triaged.removeprefix('T-')}/assessment", json=body)
    out = tmp_path / "out"

    assert export(cdeck_cli, project, "--all", "--to", str(out)).code == 0

    front, _ = parsed(out / f"{triaged}-triaged.md")
    assert front["assessment"] == {"kind": "technical", "effort": "large", "areas": ["ui"]}
    assert front["track"] == "default"
    front, _ = parsed(out / f"{untriaged}-not-yet.md")
    assert (front["assessment"], front["track"]) == (None, None)


def test_awkward_titles_and_labels_give_front_matter_that_parses_back(
    cdeck_cli: CdeckCli, project: dict, tmp_path: Path
) -> None:
    title = 'Say "hi": a\nb --- # c \\   \x7f \U0001f600'
    task = make(cdeck_cli, project, title, "--label", 'we"ird: label')
    out = tmp_path / "out"

    assert export(cdeck_cli, project, task, "--to", str(out)).code == 0

    (path,) = out.iterdir()
    front, _ = parsed(path)
    assert front["title"] == title
    assert front["labels"][0]["name"] == 'we"ird: label'


def test_with_children_takes_everything_below_and_all_takes_the_project(
    cdeck_cli: CdeckCli, project: dict, tmp_path: Path
) -> None:
    top = make(cdeck_cli, project, "Top")
    child = make(cdeck_cli, project, "Child", "--parent", top)
    make(cdeck_cli, project, "Grandchild", "--parent", child)
    make(cdeck_cli, project, "Elsewhere")
    done = make(cdeck_cli, project, "Finished")
    cdeck_cli("finish", done, cwd=project["working_dir"])

    only = tmp_path / "only"
    tree = tmp_path / "tree"
    everything = tmp_path / "everything"
    export(cdeck_cli, project, top, "--to", str(only))
    export(cdeck_cli, project, top, "--with-children", "--to", str(tree))
    result = export(cdeck_cli, project, "--all", "--to", str(everything))

    assert len(names(only)) == 1
    assert [n.split("-", 2)[2] for n in names(tree)] == ["top.md", "child.md", "grandchild.md"] or (
        sorted(n.split("-", 2)[2] for n in names(tree)) == ["child.md", "grandchild.md", "top.md"]
    )
    assert len(names(everything)) == 5
    assert "5 Tasks" in result.out
    finished = next(p for p in everything.iterdir() if p.name.endswith("finished.md"))
    front, _ = parsed(finished)
    assert front["column"] == "done" and front["finished_at"]


def test_a_file_cdeck_did_not_write_is_left_alone_and_the_rest_still_written(
    cdeck_cli: CdeckCli, project: dict, tmp_path: Path
) -> None:
    mine = make(cdeck_cli, project, "Mine")
    other = make(cdeck_cli, project, "Other")
    out = tmp_path / "out"
    out.mkdir()
    (out / f"{mine}-mine.md").write_text("my own notes\n")

    result = export(cdeck_cli, project, "--all", "--to", str(out))

    assert result.code == 1
    assert f"{mine}-mine.md" in result.err and "not written by cdeck" in result.err
    assert (out / f"{mine}-mine.md").read_text() == "my own notes\n"
    assert (out / f"{other}-other.md").exists()


def test_an_export_replaces_its_own_earlier_file_and_follows_a_rename(
    cdeck_cli: CdeckCli, project: dict, tmp_path: Path
) -> None:
    task = make(cdeck_cli, project, "Old name")
    out = tmp_path / "out"
    export(cdeck_cli, project, task, "--to", str(out))
    stranger = out / f"{task}-hand-made.md"
    stranger.write_text("not cdeck's\n")
    other_number = out / "T-9999-old-name.md"
    other_number.write_text("# written by cdeck task export: T-1\n")

    assert export(cdeck_cli, project, task, "--to", str(out)).code == 0
    cdeck_cli("edit", task, "--title", "New name", cwd=project["working_dir"])
    assert export(cdeck_cli, project, task, "--to", str(out)).code == 0

    assert names(out) == sorted(
        [f"{task}-new-name.md", f"{task}-hand-made.md", "T-9999-old-name.md"]
    )


def test_it_does_not_write_through_a_symlink(
    cdeck_cli: CdeckCli, project: dict, tmp_path: Path
) -> None:
    task = make(cdeck_cli, project, "Linked")
    out = tmp_path / "out"
    out.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("precious\n")
    (out / f"{task}-linked.md").symlink_to(victim)

    result = export(cdeck_cli, project, task, "--to", str(out))

    assert result.code == 1
    assert victim.read_text() == "precious\n"
    assert os.path.islink(out / f"{task}-linked.md")


def test_the_arguments_are_checked(cdeck_cli: CdeckCli, project: dict, tmp_path: Path) -> None:
    task = make(cdeck_cli, project, "One")
    to = str(tmp_path / "out")

    assert export(cdeck_cli, project, "--to", to).code == 1
    assert export(cdeck_cli, project, task, "--all", "--to", to).code == 1
    assert export(cdeck_cli, project, "--all", "--with-children", "--to", to).code == 1
    assert export(cdeck_cli, project, "T-99999", "--to", to).code == 1


def test_a_linked_task_exports_its_issue_and_no_comments(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict, tmp_path: Path
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    out = tmp_path / "out"

    result = export(cdeck_cli, project, f"T-{task['id']}", "--to", str(out))

    assert result.code == 0, result.err
    front, body = parsed(next(out.iterdir()))
    assert front["issue"]["number"] == 7
    assert "Comments" not in body
