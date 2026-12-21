"""Reading, validating and saving a Workflow file over the web API (ADR-0022)."""

import hashlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from workflow_helpers import MINIMAL, write_workflow

from cdeck.workflows import files

pytestmark = pytest.mark.usefixtures("web_project")


def read(client: TestClient, file_id: str) -> dict:
    response = client.get(f"/api/workflow-files/{file_id}")
    assert response.status_code == 200, response.text
    return response.json()


def text_of(name: str = "Triage", projects: str = "web") -> str:
    return MINIMAL.format(name=name, projects=projects)


def version_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_reading_gives_the_raw_text_and_a_version(client: TestClient, workflows: Path):
    text = "# keep me\n" + text_of(projects="nope")
    write_workflow(workflows, "triage", text)

    assert read(client, "triage") == {
        "id": "triage",
        "file_name": "triage.yaml",
        "name": "Triage",
        "text": text,
        "version": version_of(text.encode()),
        "error": "`projects` names 'nope', which is not a Project.",
        "unsaveable_reason": None,
    }


def listing(client: TestClient) -> dict[str, str | None]:
    response = client.get("/api/workflows")
    assert response.status_code == 200, response.text
    return {w["id"]: w["unusable_reason"] for w in response.json()}


@pytest.mark.parametrize("file_id", ["absent", "..%2Fsecret", "%2E%2E"])
def test_only_a_listed_file_can_be_read(client: TestClient, workflows: Path, file_id: str):
    (workflows.parent / "secret.yaml").write_text("password: x\n")

    response = client.get(f"/api/workflow-files/{file_id}")

    assert response.status_code == 404
    assert "password" not in response.text


@pytest.mark.parametrize(
    "text", ["version: 1\n", "name: 12\n", "name: [x]\n", "name: x\nsteps: [\n", "- name: x\n"]
)
def test_a_file_without_a_name_in_text_is_read_without_one(
    client: TestClient, workflows: Path, text: str
):
    (workflows / "flow.yml").write_text(text)

    found = read(client, "flow")

    assert (found["name"], found["file_name"]) == (None, "flow.yml")


def test_a_badly_named_file_can_be_read_but_not_saved(client: TestClient, workflows: Path):
    write_workflow(workflows, "my flow", text_of())

    found = read(client, "my%20flow")

    assert found["text"] == text_of()
    assert found["unsaveable_reason"].startswith("Rename the file")
    assert found["error"] == found["unsaveable_reason"]


def test_a_file_that_is_not_utf8_has_no_text(client: TestClient, workflows: Path):
    data = b"name: caf\xe9\n"
    (workflows / "latin.yaml").write_bytes(data)

    found = read(client, "latin")

    assert found["text"] is None
    assert found["name"] is None
    assert found["version"] == version_of(data)
    assert "UTF-8" in found["unsaveable_reason"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_file_that_may_not_be_read_says_why(client: TestClient, workflows: Path):
    write_workflow(workflows, "locked", text_of()).chmod(0)

    response = client.get("/api/workflow-files/locked")

    assert "Permission denied" in refused(response, 409, "unreadable_file")["message"]


def test_crlf_text_is_read_with_plain_newlines(client: TestClient, workflows: Path):
    data = text_of().replace("\n", "\r\n").encode()
    (workflows / "dos.yaml").write_bytes(data)

    found = read(client, "dos")

    assert found["text"] == text_of()
    assert found["version"] == version_of(data)


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        ("name: 2020-13-45\n", "month must be in 1..12"),
        ("version: 1\nprojects: [web]\nsteps: &s\n  - *s\n", "contains itself"),
        ("version: 1\nprojects: [web]\ngrants: &g {x: *g}\nsteps: []\n", "contains itself"),
        ("a: !!timestamp nonsense\n", "can't be read as YAML"),
        ("a: " + "[" * 5000 + "]" * 5000 + "\n", "can't be read as YAML"),
    ],
)
def test_a_file_that_would_crash_the_loader_is_listed_with_an_error(
    client: TestClient, workflows: Path, text: str, complaint: str
):
    write_workflow(workflows, "odd", text)

    assert complaint in listing(client)["odd"]
    assert read(client, "odd")["error"] == listing(client)["odd"]


def validate(client: TestClient, file_id: str, text: str) -> str | None:
    response = client.post(f"/api/workflow-files/{file_id}/validate", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()["error"]


@pytest.mark.parametrize(
    "text",
    [
        "version: 1\nprojects: [web]\nsteps: []\n",
        "version: 1\nprojects: [nowhere]\nsteps:\n  - {id: a, type: notify, message: Hi}\n",
        "version: 1\nprojects: [web]\ngrants: {g: {read: [~/.ssh]}}\n"
        "steps:\n  - {id: a, type: agent, grants: [g]}\n",
        "version: 1\n  projects: [web]\n",
        "version: 1\r\nprojects: [web]\r\nsteps: [\r\n",
        "just text",
        "name: 2020-13-45\n",
    ],
)
def test_validating_gives_the_error_the_listing_would_and_writes_nothing(
    client: TestClient, workflows: Path, text: str
):
    path = write_workflow(workflows, "triage", text_of())

    error = validate(client, "triage", text)

    assert path.read_text() == text_of()
    assert error
    path.write_bytes(text.encode())
    assert listing(client)["triage"] == error


def test_valid_text_has_no_error(client: TestClient, workflows: Path):
    assert validate(client, "triage", text_of()) is None


def test_validating_changes_nothing_for_open_pages(client: TestClient, workflows: Path):
    published = []
    client.app.state.changes.publish = lambda: published.append(1)

    validate(client, "triage", text_of())

    assert published == []


@pytest.mark.parametrize(
    ("output", "complaint"),
    [
        ("properties:", "`output.properties` must be a mapping"),
        ("properties: outc", "`output.properties` must be a mapping"),
        ("required: 3, properties: {a: {}}", "`output.required` must be a list"),
    ],
)
def test_a_half_written_output_is_an_error_and_not_a_crash(
    client: TestClient, workflows: Path, output: str, complaint: str
):
    text = (
        "version: 1\nprojects: [web]\nsteps:\n"
        f"  - {{id: a, type: agent, output: {{type: object, {output}}}}}\n"
    )

    assert validate(client, "flow", text) == f"Step 'a': {complaint}."


def test_a_value_used_twice_through_an_anchor_does_not_contain_itself(
    client: TestClient, workflows: Path
):
    text = text_of().replace("[go, no]", "&a [go, no]") + (
        "  - {id: again, type: gate, message: Sure, answers: *a}\n"
    )
    write_workflow(workflows, "shared", text)

    assert listing(client) == {"shared": None}


def save(client: TestClient, file_id: str, text: str, version: str, **flags: bool):
    body = {"text": text, "version": version, **flags}
    return client.put(f"/api/workflow-files/{file_id}", json=body)


def saved(client: TestClient, file_id: str, text: str, version: str, **flags: bool) -> dict:
    response = save(client, file_id, text, version, **flags)
    assert response.status_code == 200, response.text
    return response.json()


def refused(response, status: int, reason: str) -> dict:
    assert response.status_code == status, response.text
    assert response.json()["reason"] == reason
    return response.json()


def files_in(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


def test_saving_writes_the_text_and_gives_its_version(client: TestClient, workflows: Path):
    path = write_workflow(workflows, "triage", text_of())
    path.chmod(0o640)
    new = "# a comment\n" + text_of("Renamed")

    found = saved(client, "triage", new, read(client, "triage")["version"])

    assert path.read_text() == new
    assert path.stat().st_mode & 0o777 == 0o640
    assert files_in(workflows) == ["triage.yaml"]
    assert found == read(client, "triage")
    assert found["version"] == version_of(new.encode())
    assert found["error"] is None


def test_a_file_changed_on_disk_is_not_saved_over_until_asked_again(
    client: TestClient, workflows: Path
):
    path = write_workflow(workflows, "triage", text_of())
    version = read(client, "triage")["version"]
    path.write_text(text_of("Elsewhere"))

    refused(save(client, "triage", text_of("Mine"), version), 409, "file_changed")
    assert path.read_text() == text_of("Elsewhere")

    saved(client, "triage", text_of("Mine"), version, overwrite=True)
    assert path.read_text() == text_of("Mine")


def test_a_failed_write_leaves_the_file_as_it_was(
    client: TestClient, workflows: Path, monkeypatch: pytest.MonkeyPatch
):
    path = write_workflow(workflows, "triage", text_of())
    version = read(client, "triage")["version"]

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.replace", full)

    body = refused(save(client, "triage", text_of("Mine"), version), 409, "write_failed")
    assert "No space left" in body["message"]
    assert path.read_text() == text_of()
    assert files_in(workflows) == ["triage.yaml"]


def test_invalid_text_is_saved_only_when_told_to_anyway(client: TestClient, workflows: Path):
    path = write_workflow(workflows, "triage", text_of())
    version = read(client, "triage")["version"]
    bad = text_of(projects="nowhere")
    error = "`projects` names 'nowhere', which is not a Project."

    body = refused(save(client, "triage", bad, version), 422, "invalid_workflow")
    assert body["error"] == error
    assert path.read_text() == text_of()

    assert saved(client, "triage", bad, version, save_anyway=True)["error"] == error
    assert path.read_text() == bad


def test_a_changed_file_is_told_before_invalid_text(client: TestClient, workflows: Path):
    path = write_workflow(workflows, "triage", text_of())
    version = read(client, "triage")["version"]
    path.write_text(text_of("Elsewhere"))

    refused(save(client, "triage", "nonsense", version, save_anyway=True), 409, "file_changed")
    refused(save(client, "triage", "nonsense", version, overwrite=True), 422, "invalid_workflow")
    assert path.read_text() == text_of("Elsewhere")


@pytest.mark.parametrize("file_id", ["new", "..%2Fnew", "%2E%2E"])
def test_a_save_never_makes_a_file(client: TestClient, workflows: Path, file_id: str):
    response = save(client, file_id, text_of(), "x", overwrite=True, save_anyway=True)

    assert response.status_code in (404, 405), response.text
    assert files_in(workflows) == []
    assert files_in(workflows.parent) == ["workflows"]


@pytest.mark.parametrize("name", ["my flow.yaml", "-x.yml"])
def test_a_badly_named_file_is_not_saved(client: TestClient, workflows: Path, name: str):
    path = workflows / name
    path.write_text(text_of())
    version = version_of(path.read_bytes())

    response = save(client, path.stem, text_of("Mine"), version, save_anyway=True, overwrite=True)

    assert refused(response, 422, "unusable_name")["message"].startswith("Rename the file")
    assert path.read_text() == text_of()


def test_a_file_that_is_not_utf8_is_not_saved(client: TestClient, workflows: Path):
    path = workflows / "latin.yaml"
    path.write_bytes(b"name: caf\xe9\n")
    version = version_of(path.read_bytes())

    response = save(client, "latin", text_of(), version, save_anyway=True)

    refused(response, 422, "not_text")
    assert path.read_bytes() == b"name: caf\xe9\n"


def test_a_symlinked_file_is_written_through_to_its_target(
    client: TestClient, tmp_path: Path, workflows: Path
):
    target = tmp_path / "dotfiles" / "flow.txt"
    target.parent.mkdir()
    target.write_text(text_of())
    link = workflows / "triage.yaml"
    link.symlink_to(target)

    saved(client, "triage", text_of("Mine"), read(client, "triage")["version"])

    assert link.is_symlink()
    assert link.readlink() == target
    assert target.read_text() == text_of("Mine")
    assert files_in(target.parent) == ["flow.txt"]


def test_a_yml_file_keeps_its_extension(client: TestClient, workflows: Path):
    path = write_workflow(workflows, "triage", text_of(), extension=".yml")

    saved(client, "triage", text_of("Mine"), read(client, "triage")["version"])

    assert path.read_text() == text_of("Mine")
    assert files_in(workflows) == ["triage.yml"]


def test_a_crlf_file_stays_crlf(client: TestClient, workflows: Path):
    path = workflows / "dos.yaml"
    path.write_bytes(text_of().replace("\n", "\r\n").encode())

    found = saved(client, "dos", text_of("Mine"), read(client, "dos")["version"])

    assert path.read_bytes() == text_of("Mine").replace("\n", "\r\n").encode()
    assert found["version"] == version_of(path.read_bytes())


def test_a_workflow_naming_a_project_that_is_added_later_becomes_valid_at_once(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    from test_projects import make_project
    from workflow_helpers import minimal

    minimal(workflows, "flow", "later")

    [before] = client.get("/api/workflows").json()
    make_project(client, tmp_path, "later")
    [after] = client.get("/api/workflows").json()

    assert before["usable"] is False
    assert "not a Project" in before["unusable_reason"]
    assert after["usable"] is True


def sentences_of(client: TestClient, text: str) -> dict[str, str]:
    response = client.post("/api/workflow-files/triage/validate", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()["sentences"]


def test_the_check_gives_a_sentence_for_each_step_the_nested_ones_too(client: TestClient):
    text = (
        "version: 1\nprojects: [web]\nsteps:\n"
        "  - {id: look, type: agent, skill: triage}\n"
        "  - id: pick\n    type: condition\n    value: look.outcome\n"
        "    cases:\n      ok:\n        - {id: tell, type: notify, message: Done}\n"
        "    otherwise:\n      - {id: ask, type: gate, message: Fine, answers: [ok, stop]}\n"
    )

    found = sentences_of(client, text)

    assert set(found) == {"look", "pick", "tell", "ask"}
    assert "triage skill" in found["look"]
    assert "look.outcome" in found["pick"]
    assert found["tell"] == "Notifies you: Done"
    assert "ok/stop" in found["ask"]


def test_a_half_written_step_gets_the_general_sentence_of_its_kind(client: TestClient):
    text = (
        "version: 1\nprojects: [web]\nsteps:\n"
        "  - {id: a, type: notify}\n"
        "  - {id: b, type: gate, message: 7, answers: nope}\n"
        "  - {id: c, type: delegate, workflow: [x]}\n"
        "  - {type: notify, message: no id}\n"
        "  - {id: d, type: nonsense}\n"
        "  - just text\n"
    )

    found = sentences_of(client, text)

    assert found["a"] == "Notifies you."
    assert found["b"] == "Stops for your Answer."
    assert found["c"] == "Begins a Child Run for each Child Task an earlier Step made."
    assert set(found) == {"a", "b", "c"}


@pytest.mark.parametrize("text", ["version: 1\n  projects: [web]\n", "just text", "[]", ""])
def test_text_that_is_not_a_workflow_has_no_sentences(client: TestClient, text: str):
    assert sentences_of(client, text) == {}


def test_every_kind_of_the_schema_has_a_sentence_even_with_no_fields(client: TestClient):
    kinds = files.schema()["$defs"]["step"]["properties"]["type"]["enum"]
    steps = "".join(f"  - {{id: s_{kind}, type: {kind}}}\n" for kind in kinds)

    found = sentences_of(client, f"version: 1\nprojects: [web]\nsteps:\n{steps}")

    assert set(found) == {f"s_{kind}" for kind in kinds}
    assert all(sentence.endswith(".") for sentence in found.values())


def test_a_step_with_an_error_still_has_its_sentence_and_the_error_is_the_same(
    client: TestClient,
):
    text = "version: 1\nprojects: [web]\nsteps:\n  - {id: a, type: notify, message: Hi, bad: 1}\n"
    response = client.post("/api/workflow-files/triage/validate", json={"text": text})

    assert response.json()["error"]
    assert response.json()["sentences"] == {"a": "Notifies you: Hi"}


def check_of(client: TestClient, text: str) -> dict:
    response = client.post("/api/workflow-files/triage/validate", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_check_gives_reads_and_used_by_for_each_kind_of_reference(client: TestClient):
    text = (
        "version: 1\nprojects: [web]\nsteps:\n"
        "  - {id: look, type: agent, skill: triage}\n"
        "  - {id: tell, type: notify, message: 'See {{ look.outcome }} and {{ look.outcome }}'}\n"
        "  - id: pick\n    type: condition\n    value: look.outcome\n"
        "    cases:\n      ok:\n        - {id: inner, type: notify, message: '{{ tell.x }}'}\n"
        "    otherwise: []\n"
        "  - {id: mk, type: task, create: {from: look.items}}\n"
        "  - {id: ok, type: gate, message: Fine, answers: [yes, no]}\n"
        "  - {id: fan, type: delegate, tasks: mk, workflow: w, approved_by: ok}\n"
        "  - {id: wait, type: join, delegate: fan}\n"
        "  - {id: all, type: combine, join: wait}\n"
    )

    answer = check_of(client, text)

    assert answer["reads"] == {
        "look": [],
        "tell": ["look"],
        "pick": ["look"],
        "inner": ["tell"],
        "mk": ["look"],
        "ok": [],
        "fan": ["mk", "ok"],
        "wait": ["fan"],
        "all": ["wait"],
    }
    assert answer["used_by"] == {
        "look": ["tell", "pick", "mk"],
        "tell": ["inner"],
        "pick": [],
        "inner": [],
        "mk": ["fan"],
        "ok": ["fan"],
        "fan": ["wait"],
        "wait": ["all"],
        "all": [],
    }


def test_fails_on_and_track_name_the_steps_own_output_so_they_read_no_other_step(
    client: TestClient,
):
    text = (
        "version: 1\nprojects: [web]\nsteps:\n"
        "  - id: a\n    type: agent\n    prompt: hi\n"
        "    output: {type: object, required: [outcome], properties: {outcome: {type: string}}}\n"
        "    fails_on: {outcome: [blocked]}\n"
    )

    answer = check_of(client, text)

    assert answer["reads"] == {"a": []}
    assert answer["used_by"] == {"a": []}


def test_a_reference_to_a_missing_step_is_left_out_and_the_error_stays(client: TestClient):
    text = (
        "version: 1\nprojects: [web]\nsteps:\n"
        "  - {id: a, type: notify, message: '{{ ghost.x }} {{ a.y }}'}\n"
        "  - {id: w, type: join, delegate: ghost}\n"
    )

    answer = check_of(client, text)

    assert answer["error"]
    assert answer["reads"] == {"a": [], "w": []}
    assert answer["used_by"] == {"a": [], "w": []}


@pytest.mark.parametrize("text", ["just text", "[]", "", "steps: nope"])
def test_text_that_is_not_a_workflow_has_no_reads(client: TestClient, text: str):
    answer = check_of(client, text)

    assert answer["reads"] == {} and answer["used_by"] == {}


@pytest.mark.parametrize(
    "file_name", ["breakdown", "implement", "small", "triage-local", "triage", "trivial"]
)
def test_reads_and_used_by_are_exact_inverses_over_each_shipped_file(
    client: TestClient, file_name: str
):
    text = (Path(__file__).parents[2] / "docs" / "workflows" / f"{file_name}.yaml").read_text()

    answer = check_of(client, text)

    reads, used_by = answer["reads"], answer["used_by"]
    assert set(reads) == set(used_by) == set(answer["sentences"])
    assert {(a, b) for a, bs in reads.items() for b in bs} == {
        (b, a) for a, bs in used_by.items() for b in bs
    }
    assert any(reads.values())


AGENT = {"X-Cdeck-Author": "agent"}


def test_an_agent_sees_only_the_files_naming_its_project(
    client: TestClient, workflows: Path, tmp_path: Path
):
    from test_projects import make_project

    other = tmp_path / "other"
    other.mkdir()
    make_project(client, other, "docs")
    write_workflow(workflows, "mine", text_of(projects="web"))
    write_workflow(workflows, "both", text_of(projects="web, docs"))
    write_workflow(workflows, "theirs", text_of(projects="docs"))
    write_workflow(workflows, "broken", "name: [x]\n")
    project = next(p for p in client.get("/api/projects").json() if p["name"] == "web")
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "T"}).json()
    agent = {**AGENT, "X-Cdeck-Session": str(task["id"])}

    seen = client.get("/api/workflows", headers=agent)
    assert sorted(w["id"] for w in seen.json()) == ["both", "mine"]
    assert read_as(client, "mine", agent).status_code == 200
    hidden = read_as(client, "theirs", agent)
    unknown = read_as(client, "absent", agent)
    assert hidden.status_code == 404
    assert hidden.json() == {**unknown.json(), "message": hidden.json()["message"]}
    assert hidden.text.replace("theirs", "absent") == unknown.text
    assert read_as(client, "broken", agent).status_code == 404

    # A person sees and reads everything.
    assert len(client.get("/api/workflows").json()) == 4
    assert read(client, "theirs")["id"] == "theirs"


def test_an_agent_outside_a_session_sees_every_file(client: TestClient, workflows: Path):
    write_workflow(workflows, "mine", text_of(projects="web"))
    write_workflow(workflows, "theirs", text_of(projects="docs"))

    assert sorted(w["id"] for w in client.get("/api/workflows", headers=AGENT).json()) == [
        "mine",
        "theirs",
    ]
    assert read_as(client, "theirs", AGENT).status_code == 200


def test_an_agent_whose_task_is_gone_sees_every_file(client: TestClient, workflows: Path):
    write_workflow(workflows, "theirs", text_of(projects="docs"))
    gone = {**AGENT, "X-Cdeck-Session": "999999"}

    assert [w["id"] for w in client.get("/api/workflows", headers=gone).json()] == ["theirs"]
    assert read_as(client, "theirs", gone).status_code == 200


def read_as(client: TestClient, file_id: str, headers: dict[str, str]):
    return client.get(f"/api/workflow-files/{file_id}", headers=headers)


def check_text(client: TestClient, file_id: str, text: str) -> dict:
    response = client.post("/api/workflow-check", json={"id": file_id, "text": text})
    assert response.status_code == 200, response.text
    return response.json()


def test_text_is_checked_for_an_id_that_has_no_file(client: TestClient, workflows: Path):
    text = (
        "version: 1\nprojects: [web]\nsteps:\n"
        "  - id: look\n    type: agent\n    skill: triage\n"
        "    output: {type: object, required: [outcome], properties: {outcome: {type: string}}}\n"
        "  - {id: say, type: notify, message: '{{ look.outcome }}'}\n"
    )

    checked = check_text(client, "brand-new", text)

    assert checked["error"] is None
    assert checked["location"] is None
    assert set(checked["sentences"]) == {"look", "say"}
    assert checked["reads"]["say"] == ["look"]
    assert checked["used_by"]["look"] == ["say"]
    assert not (workflows / "brand-new.yaml").exists()
    assert (
        checked == client.post("/api/workflow-files/brand-new/validate", json={"text": text}).json()
    )


def test_invalid_text_is_checked_with_its_place_and_still_described(client: TestClient):
    text = "version: 1\nprojects: [web]\nsteps:\n  - {id: a, type: agent, skill: triage, nope: 1}\n"

    checked = check_text(client, "brand-new", text)

    assert checked["error"]
    assert checked["location"]["step"] == [0]
    assert "a" in checked["sentences"]


REPEAT_FILE = (
    "version: 2\nprojects: [web]\nsteps:\n"
    "  - id: polish\n    type: repeat\n    max: 2\n"
    "    until: {value: review.verdict, in: [clean]}\n"
    "    steps:\n"
    "      - id: review\n        type: model\n        prompt: Is it clean?\n"
    "        output:\n          type: object\n          required: [verdict]\n"
    "          properties: {verdict: {type: string, enum: [clean, fix]}}\n"
    "@@"
)


def REPEAT_WITH(more: str) -> str:
    return REPEAT_FILE.replace("@@", more)


def test_an_error_in_a_repeat_body_step_is_placed_on_that_step(client: TestClient):
    text = REPEAT_WITH("      - {id: fix, type: agent, nope: 1}\n")

    checked = check_text(client, "brand-new", text)

    assert checked["error"]
    assert checked["location"]["step"] == [0, "steps", 1]
    assert checked["location"]["field"] == []


def test_a_field_error_in_a_repeat_body_step_is_a_field_of_that_step(client: TestClient):
    text = REPEAT_WITH("      - {id: say, type: notify, message: 3}\n")

    checked = check_text(client, "brand-new", text)

    assert checked["location"] == {"step": [0, "steps", 1], "field": ["message"]}


def test_an_error_in_a_condition_inside_a_repeat_body_is_placed_through_both(client: TestClient):
    inner = (
        "      - id: decide\n        type: condition\n        value: review.verdict\n"
        "        cases:\n          clean: []\n          fix:\n"
        "            - {id: say, type: notify, message: 3}\n"
        "        otherwise: []\n"
    )

    checked = check_text(client, "brand-new", REPEAT_WITH(inner))

    assert checked["location"] == {"step": [0, "steps", 1, 1, 0], "field": ["message"]}


def test_an_error_in_the_repeats_own_fields_stays_on_the_repeat(client: TestClient):
    text = REPEAT_WITH("").replace("max: 2", "max: 9")

    checked = check_text(client, "brand-new", text)

    assert checked["location"] == {"step": [0], "field": ["max"]}


def test_a_new_id_that_is_not_allowed_is_an_error(client: TestClient):
    text = "version: 1\nprojects: [web]\nsteps: []\n"

    checked = check_text(client, "Not Allowed!", text)

    assert checked["error"]
    assert "name" in checked["error"].lower() or "allowed" in checked["error"].lower()


def test_an_agent_validating_a_file_it_cannot_see_is_answered_as_for_an_unknown_id(
    client: TestClient, workflows: Path, tmp_path: Path
):
    from test_projects import make_project

    other = tmp_path / "other"
    other.mkdir()
    make_project(client, other, "docs")
    write_workflow(workflows, "theirs", text_of(projects="docs"))
    project = next(p for p in client.get("/api/projects").json() if p["name"] == "web")
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "T"}).json()
    agent = {**AGENT, "X-Cdeck-Session": str(task["id"])}
    text = text_of(projects="web")

    def asked(file_id: str):
        return client.post(
            f"/api/workflow-files/{file_id}/validate", json={"text": text}, headers=agent
        )

    hidden, unknown = asked("theirs"), asked("absent")

    assert hidden.status_code == unknown.status_code
    assert hidden.text == unknown.text
