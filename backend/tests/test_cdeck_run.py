"""`cdeck run list, show` and `log`: reading a Run, which is all a Session may do with one."""

import json
from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli
from fastapi.testclient import TestClient
from run_helpers import (
    GOOD_OUTPUT,
    TRIAGE_LOCAL,
    attempt_directory,
    dispatched,
    finished,
)
from test_agent_step_runs import succeeds
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.cli.api import SANDBOX_RULES


@pytest.fixture
def setup(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    return {"project": project, "claude": claude}


def make_run(client: TestClient, setup: dict, output: dict | None = None) -> tuple[dict, dict]:
    """A finished Run on a new Task; one whose output fails the schema when `output` is bad."""
    task = make_task(client, setup["project"]["id"], "Fix the thing")
    succeeds(setup["claude"], output)
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    return task, run


def without_ids(value):
    """What the API gives, without the Task ids that `--json` leaves out."""
    if isinstance(value, list):
        return [without_ids(item) for item in value]
    if not isinstance(value, dict):
        return value
    left_out = ("task_id", "dropped_blocker_id")
    return {key: without_ids(item) for key, item in value.items() if key not in left_out}


def write_events(run: dict, count: int) -> None:
    lines = [json.dumps({"kind": "note", "n": n, "text": "x" * 300}) for n in range(count)]
    (attempt_directory(run) / "events.jsonl").write_text("\n".join(lines) + "\n")


def test_list_shows_a_tasks_runs_newest_first_and_json_is_the_apis_list(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    task, first = make_run(client, setup)
    succeeds(setup["claude"])
    second = finished(client, dispatched(client, task["id"], "triage")["id"])

    text = cdeck_cli.run("list", f"T-{task['id']}")
    as_json = cdeck_cli.run("list", f"T-{task['id']}", "--json")

    assert text.code == 0
    lines = text.out.splitlines()
    assert [line.split("  ")[0] for line in lines] == [f"R-{second['id']}", f"R-{first['id']}"]
    assert f"T-{task['id']}" in lines[0] and "completed" in lines[0]
    assert as_json.json() == without_ids(client.get(f"/api/tasks/{task['id']}/runs").json())


def test_list_without_a_task_lists_the_projects_runs(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    task, run = make_run(client, setup)

    text = cdeck_cli.run("list", cwd=setup["project"]["working_dir"])
    as_json = cdeck_cli.run("list", "--json", "-p", "mine")

    assert text.out.startswith(f"R-{run['id']}  T-{task['id']}  ")
    listed = client.get(f"/api/projects/{setup['project']['id']}/runs").json()
    assert as_json.json() == without_ids(listed)


def test_list_of_a_task_without_runs_says_so(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    task = make_task(client, setup["project"]["id"], "idle")

    result = cdeck_cli.run("list", f"T-{task['id']}")

    assert (result.code, result.out.strip(), result.err) == (0, "No Runs.", "")


def test_show_prints_the_header_the_steps_and_the_attempts_by_run_or_by_task(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    task, run = make_run(client, setup, {"outcome": "shrug", "comment": "x"})

    results = [
        cdeck_cli.run("show", ref)
        for ref in (str(run["id"]), f"R-{run['id']}", f"r-{run['id']}", f"T-{task['id']}")
    ]

    assert {r.out for r in results} == {results[0].out}
    out = results[0].out
    assert (results[0].code, results[0].err) == (0, "")
    assert out.splitlines()[0] == f"R-{run['id']}: T-{task['id']} Fix the thing"
    assert "State: failed" in out
    assert "triage  agent  failed  failed: output_not_matching_schema" in out
    assert "shrug" in out
    assert "attempt 1  failed" in out
    assert "3 turns" in out and "$0.01" in out


def test_show_json_is_the_run_without_task_ids(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    _, run = make_run(client, setup)

    result = cdeck_cli.run("show", f"R-{run['id']}", "--json")

    read = client.get(f"/api/runs/{run['id']}").json()
    assert result.json() == without_ids(read)


def test_show_output_prints_a_steps_output_as_json(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    _, run = make_run(client, setup)

    result = cdeck_cli.run("show", f"R-{run['id']}", "--output", "triage")

    assert result.out == json.dumps(GOOD_OUTPUT, indent=2) + "\n"


def test_show_output_of_a_step_without_one_is_null(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    _, run = make_run(client, setup, {"outcome": "shrug", "comment": "x"})

    result = cdeck_cli.run("show", f"R-{run['id']}", "--output", "triage")

    assert result.out == "null\n"


def test_show_output_of_an_unknown_step_lists_the_keys(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    _, run = make_run(client, setup)

    result = cdeck_cli.run("show", f"R-{run['id']}", "--output", "nope")

    assert (result.code, result.out) == (1, "")
    assert result.err.count("\n") == 1 and "Its Steps are: triage." in result.err


def test_log_defaults_to_the_failed_steps_last_attempt_and_the_last_200_events(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    _, run = make_run(client, setup, {"outcome": "shrug", "comment": "x"})
    write_events(run, 250)

    result = cdeck_cli.run("log", f"R-{run['id']}")

    lines = result.out.splitlines()
    assert result.code == 0
    assert lines[0].startswith(f"R-{run['id']}, Step triage, Attempt 1")
    assert "50 earlier events left out" in lines[1]
    assert len(lines) == 2 + 200
    assert '"n": 50' in lines[2] and '"n": 249' in lines[-1]
    assert all(len(line) <= 200 for line in lines[2:])


def test_log_all_prints_every_event_and_json_the_events_list(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    _, run = make_run(client, setup)
    write_events(run, 250)

    everything = cdeck_cli.run("log", f"R-{run['id']}", "--all")
    as_json = cdeck_cli.run("log", f"R-{run['id']}", "--json")
    all_json = cdeck_cli.run("log", f"R-{run['id']}", "--json", "--all")

    assert len(everything.out.splitlines()) == 1 + 250
    assert [e["n"] for e in as_json.json()] == list(range(50, 250))
    assert len(all_json.json()) == 250


def test_log_picks_a_step_and_an_attempt_by_key_and_number(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    _, run = make_run(client, setup)
    write_events(run, 3)

    ok = cdeck_cli.run("log", f"R-{run['id']}", "--step", "triage", "--attempt", "1")
    no_step = cdeck_cli.run("log", f"R-{run['id']}", "--step", "nope")
    no_attempt = cdeck_cli.run("log", f"R-{run['id']}", "--attempt", "7")

    assert ok.code == 0 and len(ok.out.splitlines()) == 4
    assert (no_step.code, no_step.out) == (1, "")
    assert "Its Steps are: triage." in no_step.err
    assert (no_attempt.code, no_attempt.out) == (1, "")
    assert "has no Attempt 7. Its Attempts are: 1." in no_attempt.err


@pytest.mark.parametrize("ref", ["R-9999", "9999"])
def test_a_run_that_does_not_exist_is_one_line_on_standard_error(
    cdeck_cli: CdeckCli, ref: str
) -> None:
    for command in ("show", "log"):
        result = cdeck_cli.run(command, ref)

        assert (result.code, result.out) == (1, "")
        assert result.err.count("\n") == 1


def test_a_task_without_runs_and_a_name_that_does_not_parse_are_errors(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict
) -> None:
    task = make_task(client, setup["project"]["id"], "idle")

    none = cdeck_cli.run("show", f"T-{task['id']}")
    bad = cdeck_cli.run("show", "banana")

    assert (none.code, none.out, none.err) == (1, "", f"cdeck: T-{task['id']} has no Runs.\n")
    assert (bad.code, bad.out) == (1, "")
    assert "does not name a Run" in bad.err


def test_a_run_of_another_project_than_the_one_named_is_refused(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict, tmp_path: Path
) -> None:
    _, run = make_run(client, setup)
    make_project(client, tmp_path, "other")

    for command in ("show", "log"):
        result = cdeck_cli.run(command, f"R-{run['id']}", "-p", "other")

        assert (result.code, result.out) == (1, "")
        assert result.err == f"cdeck: R-{run['id']} is not a Run of the Project 'other'.\n"


def test_listing_the_runs_of_a_task_of_another_project_than_the_one_named_is_refused(
    client: TestClient, cdeck_cli: CdeckCli, setup: dict, tmp_path: Path
) -> None:
    task, _ = make_run(client, setup)
    idle = make_task(client, setup["project"]["id"], "idle")
    make_project(client, tmp_path, "other")

    for target in (task, idle):
        result = cdeck_cli.run("list", f"T-{target['id']}", "-p", "other")

        assert (result.code, result.out) == (1, "")
        assert result.err == f"cdeck: This Project has no Task {target['number']}.\n"


def test_the_sandbox_message_gives_the_rules_for_both_groups() -> None:
    assert 'pattern = ["cdeck", "task"]' in SANDBOX_RULES[0]
    assert 'pattern = ["cdeck", "run"], decision = "allow"' in SANDBOX_RULES[1]
