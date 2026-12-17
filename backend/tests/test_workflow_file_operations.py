"""Creating, renaming, duplicating and deleting Workflow files over the web API (ADR-0022)."""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from run_helpers import dispatched, get_run
from test_projects import make_project
from test_tasks import make_task
from test_workflow_files import files_in, listing, read, refused, text_of, version_of
from workflow_helpers import write_workflow

pytestmark = pytest.mark.usefixtures("web_project")


def create(client: TestClient, file_id: str, projects: list[str]):
    return client.post("/api/workflow-files", json={"id": file_id, "projects": projects})


def test_creating_writes_a_minimal_valid_file_that_is_listed(client: TestClient, workflows: Path):
    workflows.rmdir()

    response = create(client, "fresh", ["web"])

    assert response.status_code == 201, response.text
    assert response.json() == read(client, "fresh")
    assert response.json()["file_name"] == "fresh.yaml"
    assert response.json()["error"] is None
    assert listing(client) == {"fresh": None}
    assert files_in(workflows) == ["fresh.yaml"]
    assert (workflows / "fresh.yaml").read_text() == (
        "version: 1\n"
        "projects: [web]\n"
        "steps:\n"
        "  - id: notify\n"
        "    type: notify\n"
        "    message: Done.\n"
    )


@pytest.mark.parametrize("name", ["yes: [it], is", "null", "123", "2020-01-01", "a #b", "čaj"])
def test_a_project_name_is_written_so_that_it_is_read_back_as_text(
    client: TestClient, tmp_path: Path, workflows: Path, name: str
):
    make_project(client, tmp_path, name)

    created = create(client, "fresh", ["web", name])

    assert created.status_code == 201, created.text
    assert created.json()["error"] is None


@pytest.mark.parametrize("projects", [[], ["nowhere"], ["web", "web"]])
def test_a_file_that_would_not_be_valid_is_not_created(
    client: TestClient, workflows: Path, projects: list[str]
):
    body = refused(create(client, "fresh", projects), 422, "invalid_workflow")

    assert "projects" in body["message"]
    assert files_in(workflows) == []


@pytest.mark.parametrize("file_id", ["", "my flow", "-x", ".x", "../x", "a/b", "ž"])
def test_a_name_the_loader_does_not_accept_is_refused(
    client: TestClient, workflows: Path, file_id: str
):
    body = refused(create(client, file_id, ["web"]), 422, "unusable_name")

    assert "ASCII letters" in body["message"]
    assert files_in(workflows) == []
    assert files_in(workflows.parent) == ["workflows"]


@pytest.mark.parametrize("taken", ["flow.yaml", "flow.yml"])
def test_a_name_taken_by_either_extension_is_refused(
    client: TestClient, workflows: Path, taken: str
):
    (workflows / taken).write_text("mine\n")

    body = refused(create(client, "flow", ["web"]), 409, "name_taken")

    assert taken in body["message"]
    assert files_in(workflows) == [taken]
    assert (workflows / taken).read_text() == "mine\n"


def test_a_name_held_by_a_broken_symlink_is_taken(
    client: TestClient, tmp_path: Path, workflows: Path
):
    (workflows / "flow.yaml").symlink_to(tmp_path / "gone")

    refused(create(client, "flow", ["web"]), 409, "name_taken")

    assert not (tmp_path / "gone").exists()


def test_a_failed_create_leaves_nothing(
    client: TestClient, workflows: Path, monkeypatch: pytest.MonkeyPatch
):
    def full(*_, **__):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.link", full)

    body = refused(create(client, "flow", ["web"]), 409, "write_failed")

    assert "No space left" in body["message"]
    assert files_in(workflows) == []


def rename(client: TestClient, file_id: str, new_id: str, version: str):
    body = {"new_id": new_id, "version": version}
    return client.post(f"/api/workflow-files/{file_id}/rename", json=body)


def delete(client: TestClient, file_id: str, version: str):
    return client.request("DELETE", f"/api/workflow-files/{file_id}", json={"version": version})


@pytest.mark.parametrize("extension", [".yaml", ".yml"])
def test_renaming_moves_the_file_and_keeps_its_extension_and_content(
    client: TestClient, workflows: Path, extension: str
):
    path = write_workflow(workflows, "triage", text_of(), extension=extension)
    path.chmod(0o640)

    response = rename(client, "triage", "sorting", read(client, "triage")["version"])

    assert response.status_code == 200, response.text
    assert response.json() == read(client, "sorting")
    assert files_in(workflows) == [f"sorting{extension}"]
    moved = workflows / f"sorting{extension}"
    assert moved.read_text() == text_of()
    assert moved.stat().st_mode & 0o777 == 0o640
    assert listing(client) == {"sorting": None}


@pytest.mark.parametrize(
    ("name", "data"),
    [("my flow", b"nonsense"), ("-bad", b"[\n"), ("latin", b"name: caf\xe9\n")],
)
def test_an_invalid_file_can_be_renamed_and_deleted(
    client: TestClient, workflows: Path, name: str, data: bytes
):
    (workflows / f"{name}.yml").write_bytes(data)

    response = rename(client, name.replace(" ", "%20"), "better", version_of(data))

    assert response.status_code == 200, response.text
    assert (workflows / "better.yml").read_bytes() == data
    assert files_in(workflows) == ["better.yml"]

    assert delete(client, "better", version_of(data)).status_code == 204
    assert files_in(workflows) == []


def test_a_badly_named_file_can_be_deleted(client: TestClient, workflows: Path):
    path = write_workflow(workflows, "my flow", text_of())

    assert delete(client, "my%20flow", version_of(path.read_bytes())).status_code == 204
    assert files_in(workflows) == []


@pytest.mark.parametrize("new_id", ["my flow", "../x", "a/b", ""])
def test_a_rename_to_a_name_not_allowed_is_refused(
    client: TestClient, workflows: Path, new_id: str
):
    write_workflow(workflows, "triage", text_of())

    response = rename(client, "triage", new_id, read(client, "triage")["version"])

    refused(response, 422, "unusable_name")
    assert files_in(workflows) == ["triage.yaml"]
    assert files_in(workflows.parent) == ["workflows"]


@pytest.mark.parametrize(
    ("extension", "taken"),
    [
        (".yaml", "other.yaml"),
        (".yaml", "other.yml"),
        (".yml", "other.yaml"),
        (".yaml", "triage.yaml"),
    ],
)
def test_a_rename_onto_a_taken_name_is_refused(
    client: TestClient, workflows: Path, extension: str, taken: str
):
    write_workflow(workflows, "triage", text_of(), extension=extension)
    if taken != "triage.yaml":
        write_workflow(workflows, "other", text_of("Other"), extension=Path(taken).suffix)
    before = {p.name: p.read_text() for p in workflows.iterdir()}

    response = rename(client, "triage", Path(taken).stem, read(client, "triage")["version"])

    refused(response, 409, "name_taken")
    assert {p.name: p.read_text() for p in workflows.iterdir()} == before


def test_a_file_changed_since_it_was_read_is_neither_renamed_nor_deleted(
    client: TestClient, workflows: Path
):
    path = write_workflow(workflows, "triage", text_of())
    version = read(client, "triage")["version"]
    path.write_text(text_of("Elsewhere"))

    refused(rename(client, "triage", "other", version), 409, "file_changed")
    refused(delete(client, "triage", version), 409, "file_changed")

    assert files_in(workflows) == ["triage.yaml"]
    assert path.read_text() == text_of("Elsewhere")


@pytest.mark.parametrize("file_id", ["absent", "..%2Fsecret", "%2E%2E"])
def test_only_a_listed_file_is_renamed_or_deleted(
    client: TestClient, workflows: Path, file_id: str
):
    secret = workflows.parent / "secret.yaml"
    secret.write_text("password: x\n")
    version = version_of(secret.read_bytes())

    assert rename(client, file_id, "stolen", version).status_code in (404, 405)
    assert delete(client, file_id, version).status_code in (404, 405)

    assert secret.read_text() == "password: x\n"
    assert files_in(workflows) == []


@pytest.mark.parametrize("relative", [False, True])
def test_renaming_and_deleting_a_symlink_act_on_the_link(
    client: TestClient, tmp_path: Path, workflows: Path, relative: bool
):
    target = tmp_path / "dotfiles" / "flow.txt"
    target.parent.mkdir()
    target.write_text(text_of())
    pointed = Path(os.path.relpath(target, workflows)) if relative else target
    (workflows / "triage.yaml").symlink_to(pointed)
    version = version_of(target.read_bytes())

    assert rename(client, "triage", "moved", version).status_code == 200

    link = workflows / "moved.yaml"
    assert link.is_symlink() and link.readlink() == pointed
    assert files_in(workflows) == ["moved.yaml"]

    assert delete(client, "moved", version).status_code == 204
    assert files_in(workflows) == []
    assert target.read_text() == text_of()


def test_renaming_a_file_named_after_its_id_renames_its_name_too(
    client: TestClient, workflows: Path
):
    text = "# mine\n" + text_of("a").replace("\n", "\r\n")
    path = write_workflow(workflows, "a", text)
    path.chmod(0o640)

    response = rename(client, "a", "b", version_of(path.read_bytes()))

    assert response.status_code == 200, response.text
    assert response.json()["name"] == "b"
    assert files_in(workflows) == ["b.yaml"]
    moved = workflows / "b.yaml"
    assert moved.read_bytes() == text.replace("name: a", "name: b").encode()
    assert moved.stat().st_mode & 0o777 == 0o640
    assert {w["id"]: w["name"] for w in client.get("/api/workflows").json()} == {"b": "b"}


@pytest.mark.parametrize("new_id", ["123", "true", "1.0"])
def test_a_name_carried_over_is_written_so_that_it_is_read_back_as_text(
    client: TestClient, workflows: Path, new_id: str
):
    path = write_workflow(workflows, "a", text_of("a"))

    response = rename(client, "a", new_id, version_of(path.read_bytes()))

    assert response.status_code == 200, response.text
    assert response.json()["name"] == new_id
    assert response.json()["error"] is None


@pytest.mark.parametrize(
    "text",
    [text_of("Something else"), text_of().replace("name: Triage\n", ""), "name: *a\n"],
    ids=["custom", "absent", "unreadable"],
)
def test_renaming_keeps_any_other_name_as_written(client: TestClient, workflows: Path, text: str):
    (workflows / "a.yaml").write_text(text)

    assert rename(client, "a", "b", version_of(text.encode())).status_code == 200

    assert (workflows / "b.yaml").read_text() == text
    assert files_in(workflows) == ["b.yaml"]


def test_renaming_a_symlink_leaves_the_name_in_its_target_alone(
    client: TestClient, tmp_path: Path, workflows: Path
):
    target = tmp_path / "flow.txt"
    target.write_text(text_of("triage"))
    (workflows / "triage.yaml").symlink_to(target)

    assert rename(client, "triage", "moved", version_of(target.read_bytes())).status_code == 200

    assert (workflows / "moved.yaml").is_symlink()
    assert target.read_text() == text_of("triage")


def test_a_refused_rename_of_a_file_named_after_its_id_leaves_it_as_it_was(
    client: TestClient, workflows: Path
):
    path = write_workflow(workflows, "a", text_of("a"))
    write_workflow(workflows, "b", text_of("b"), extension=".yml")
    version = version_of(path.read_bytes())

    refused(rename(client, "a", "b", version), 409, "name_taken")
    refused(rename(client, "a", "my flow", version), 422, "unusable_name")
    refused(rename(client, "a", "c", version_of(b"old")), 409, "file_changed")

    assert files_in(workflows) == ["a.yaml", "b.yml"]
    assert path.read_text() == text_of("a")


def test_renaming_and_deleting_leave_existing_runs_alone(
    client: TestClient, tmp_path: Path, workflows: Path
):
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", text_of("Triage", "mine"))
    task = make_task(client, project["id"], "a task")
    run = dispatched(client, task["id"], "triage")
    before = get_run(client, run["id"])
    version = read(client, "triage")["version"]

    assert rename(client, "triage", "moved", version).status_code == 200
    assert get_run(client, run["id"]) == before

    assert delete(client, "moved", version).status_code == 204
    assert get_run(client, run["id"]) == before


def duplicate(client: TestClient, file_id: str, new_id: str):
    return client.post(f"/api/workflow-files/{file_id}/duplicate", json={"new_id": new_id})


def duplicated(client: TestClient, workflows: Path, data: bytes) -> bytes:
    """What the copy of a file holding `data` holds."""
    (workflows / "flow.yaml").write_bytes(data)
    response = duplicate(client, "flow", "flow-copy")
    assert response.status_code == 201, response.text
    assert response.json() == read(client, "flow-copy")
    assert (workflows / "flow.yaml").read_bytes() == data
    return (workflows / "flow-copy.yaml").read_bytes()


@pytest.mark.parametrize("extension", [".yaml", ".yml"])
def test_a_file_without_a_trigger_or_a_name_is_copied_as_it_is(
    client: TestClient, workflows: Path, extension: str
):
    text = "# mine\n" + text_of().replace("name: Triage\n", "")
    path = write_workflow(workflows, "triage", text, extension=extension)
    path.chmod(0o640)

    response = duplicate(client, "triage", "triage-copy")

    assert response.status_code == 201, response.text
    assert response.json()["id"] == "triage-copy"
    assert files_in(workflows) == [f"triage-copy{extension}", f"triage{extension}"]
    copy = workflows / f"triage-copy{extension}"
    assert copy.read_text() == text
    assert copy.stat().st_mode & 0o777 == 0o640
    assert path.read_text() == text


# A file with a Trigger written as `trigger`, between comments that must all be kept.
AROUND = """\
# Heading
version: 1
projects: [web]
{trigger}
# After the Trigger
description: >-
  Folded,
  as written.
steps:
  - {{ id: ask, type: gate, message: Go, answers: [go, no] }}  # flow
"""


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        pytest.param(
            "trigger:\n  label: needs-triage",
            "trigger:\n  label: needs-triage\n  enabled: false",
            id="block",
        ),
        pytest.param(
            "trigger:\n    # which\n    label: needs-triage  # why",
            "trigger:\n    # which\n    label: needs-triage  # why\n    enabled: false",
            id="block with comments",
        ),
        pytest.param(
            "trigger:\n  label: >-\n    needs-triage\n",
            "trigger:\n  label: >-\n    needs-triage\n  enabled: false\n",
            id="block scalar",
        ),
        pytest.param(
            "trigger:\n  enabled: true  # on\n  label: x",
            "trigger:\n  enabled: false  # on\n  label: x",
            id="enabled",
        ),
        pytest.param(
            "trigger: {label: x, enabled: True}",
            "trigger: {label: x, enabled: false}",
            id="flow enabled",
        ),
        pytest.param(
            "trigger: { label: x }  # why",
            "trigger: { label: x, enabled: false }  # why",
            id="flow",
        ),
        pytest.param(
            "trigger: {\n  label: x,  # why\n}",
            "trigger: {\n  label: x, enabled: false,  # why\n}",
            id="flow over lines",
        ),
        pytest.param(
            "trigger:\n  label: x\n  enabled: false  # already",
            "trigger:\n  label: x\n  enabled: false  # already",
            id="already off",
        ),
    ],
)
def test_the_copy_has_its_trigger_off_and_all_else_as_written(
    client: TestClient, workflows: Path, trigger: str, expected: str
):
    copy = duplicated(client, workflows, AROUND.format(trigger=trigger).encode())

    assert copy.decode() == AROUND.format(trigger=expected)
    assert listing(client) == {"flow": None, "flow-copy": None}
    states = {w["id"]: w["trigger_state"] for w in client.get("/api/workflows").json()}
    assert states["flow-copy"] == "disabled"


def test_a_trigger_at_the_end_of_a_file_without_a_last_newline(client: TestClient, workflows: Path):
    text = text_of() + "trigger:\n  label: x"

    copy = duplicated(client, workflows, text.encode())

    assert copy.decode() == (text + "\n  enabled: false").replace("Triage", "flow-copy")


def test_the_copy_of_a_crlf_file_stays_crlf(client: TestClient, workflows: Path):
    data = (text_of() + "trigger:\n  label: čaj\n# end\n").replace("\n", "\r\n").encode()

    copy = duplicated(client, workflows, data)

    assert copy == data.replace(b"# end", b"  enabled: false\r\n# end").replace(
        b"name: Triage", b"name: flow-copy"
    )


def test_the_reference_workflow_with_a_trigger_keeps_every_other_byte(
    client: TestClient, tmp_path: Path, workflows: Path
):
    make_project(client, tmp_path, "cdeck")
    reference = Path(__file__).parents[2] / "docs" / "workflows" / "triage.yaml"
    text = reference.read_text().replace(
        "projects: [cdeck]\n", "projects: [cdeck]\ntrigger:\n  label: needs-triage\n"
    )

    copy = duplicated(client, workflows, text.encode())

    assert copy.decode() == text.replace(
        "  label: needs-triage\n", "  label: needs-triage\n  enabled: false\n"
    ).replace("\nname: triage\n", "\nname: flow-copy\n")
    assert read(client, "flow-copy")["error"] is None


def test_the_trigger_of_an_invalid_file_is_switched_off_too(client: TestClient, workflows: Path):
    copy = duplicated(client, workflows, b"trigger:\n  label: x\nnonsense: 1\n")

    assert copy == b"trigger:\n  label: x\n  enabled: false\nnonsense: 1\n"


# None of these can run, so there is nothing to switch off.
@pytest.mark.parametrize(
    "text",
    ["trigger:\n  label: x\nsteps: [\n", "name: 2020-13-45\ntrigger: {label: x}\n", "just text"],
)
def test_a_file_that_cannot_be_read_as_yaml_is_copied_as_it_is(
    client: TestClient, workflows: Path, text: str
):
    assert duplicated(client, workflows, text.encode()) == text.encode()


@pytest.mark.parametrize(
    "text",
    [
        "x: &t {label: x}\ntrigger: *t\n",
        "description: &on true\ntrigger: {label: x, enabled: *on}\n",
        "x: &t\n  trigger: {label: x}\n<<: *t\n",
        "trigger: &t\n  label: x\nx: *t\n",
    ],
)
def test_a_trigger_that_cannot_be_switched_off_in_place_stops_the_copy(
    client: TestClient, workflows: Path, text: str
):
    (workflows / "flow.yaml").write_text(text)

    body = refused(duplicate(client, "flow", "flow-copy"), 422, "trigger_not_switched_off")

    assert "enabled: false" in body["message"]
    assert files_in(workflows) == ["flow.yaml"]


def test_the_copy_is_named_after_its_id_with_all_else_as_written(
    client: TestClient, workflows: Path
):
    data = (
        (
            "# top\nname: triage-local  # shown\n"
            + text_of().replace("name: Triage\n", "")
            + "trigger:\n  label: x\n"
        )
        .replace("\n", "\r\n")
        .encode()
    )

    copy = duplicated(client, workflows, data)

    assert copy == data.replace(b"name: triage-local", b"name: flow-copy").replace(
        b"  label: x\r\n", b"  label: x\r\n  enabled: false\r\n"
    )
    assert read(client, "flow-copy")["name"] == "flow-copy"


@pytest.mark.parametrize("new_id", ["123", "true", "null", "yes", "1.0"])
def test_a_copy_named_like_a_number_is_named_with_text(
    client: TestClient, workflows: Path, new_id: str
):
    write_workflow(workflows, "triage", text_of())

    response = duplicate(client, "triage", new_id)

    assert response.status_code == 201, response.text
    assert response.json()["name"] == new_id
    assert response.json()["error"] is None


@pytest.mark.parametrize(
    "text",
    [
        text_of().replace("name: Triage", "x: &n Triage\nname: *n"),
        text_of().replace("name: Triage", "name: [Triage]"),
    ],
    ids=["alias", "flow"],
)
def test_a_name_that_cannot_be_changed_in_place_does_not_stop_the_copy(
    client: TestClient, workflows: Path, text: str
):
    assert duplicated(client, workflows, text.encode()).decode() == text


def test_neither_creating_nor_duplicating_asks_to_confirm_a_widening(
    client: TestClient, workflows: Path
):
    text = text_of() + "grants: {net: {domains: [example.com]}}\ntrigger: {label: x}\n"
    write_workflow(workflows, "triage", text)

    assert create(client, "fresh", ["web"]).status_code == 201
    assert duplicate(client, "triage", "other").status_code == 201
    assert read(client, "other")["error"] is None


def test_a_badly_named_file_can_be_duplicated_under_a_good_name(
    client: TestClient, workflows: Path
):
    write_workflow(workflows, "my flow", text_of())

    assert duplicate(client, "my%20flow", "my-flow").status_code == 201
    assert files_in(workflows) == ["my flow.yaml", "my-flow.yaml"]


def test_the_copy_of_a_symlink_is_a_file_of_its_own(
    client: TestClient, tmp_path: Path, workflows: Path
):
    target = tmp_path / "flow.txt"
    target.write_text(text_of() + "trigger: {label: x}\n")
    (workflows / "triage.yaml").symlink_to(target)

    assert duplicate(client, "triage", "other").status_code == 201

    assert not (workflows / "other.yaml").is_symlink()
    assert target.read_text() == text_of() + "trigger: {label: x}\n"


def test_a_file_that_is_not_utf8_is_not_duplicated(client: TestClient, workflows: Path):
    (workflows / "latin.yaml").write_bytes(b"name: caf\xe9\n")

    refused(duplicate(client, "latin", "other"), 422, "not_text")

    assert files_in(workflows) == ["latin.yaml"]


@pytest.mark.parametrize(
    ("new_id", "status", "reason"),
    [
        ("my flow", 422, "unusable_name"),
        ("../x", 422, "unusable_name"),
        ("triage", 409, "name_taken"),
        ("other", 409, "name_taken"),
    ],
)
def test_a_duplicate_under_a_refused_name_writes_nothing(
    client: TestClient, workflows: Path, new_id: str, status: int, reason: str
):
    write_workflow(workflows, "triage", text_of())
    write_workflow(workflows, "other", "mine\n", extension=".yml")

    refused(duplicate(client, "triage", new_id), status, reason)

    assert files_in(workflows) == ["other.yml", "triage.yaml"]
    assert files_in(workflows.parent) == ["workflows"]


def test_only_a_listed_file_is_duplicated(client: TestClient, workflows: Path):
    refused(duplicate(client, "absent", "other"), 404, "no_workflow_file")
    assert files_in(workflows) == []
