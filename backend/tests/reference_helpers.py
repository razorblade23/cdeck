"""What the tests of the reference Workflows `trivial.yaml` and `small.yaml` share: the shipped
files' directory, the outputs the stand-in Agent returns for each of their Steps, and a Run of one
of them to its end.
"""

import shutil
import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from run_helpers import approved_text, dispatched, finished, get_run
from test_findings import finding
from test_tasks import board
from test_triage_pipeline import REPO, a_project
from track_helpers import assess, pick, tick_all
from worktree_helpers import updated

WORKFLOWS = Path(__file__).parents[2] / "docs" / "workflows"
BRIEF = "## Agent brief\nFix the crash on startup."
SKILLS = [
    "mattpocock-skills:triage",
    "mattpocock-skills:implement",
    "mattpocock-skills:code-review",
    "mattpocock-skills:pr",
]
NOT_ESCALATING = {"reason": "-"}


def installed(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, *files: str
) -> tuple[dict, dict]:
    """Project `cdeck` with the shipped `files` installed, all picked for their Tracks, and a Task
    of Issue 1."""
    for name in files:
        shutil.copy(WORKFLOWS / f"{name}.yaml", workflows)
    github.open_issue(REPO, 1, "It crashes", "Help.", labels=("needs-triage",))
    project = a_project(client, tmp_path, parallel=True)
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    picks = {"triage": "triage", "trivial": "trivial", "small": "small", "large": "breakdown"}
    pick(client, project["id"], **{k: v for k, v in picks.items() if v in files})
    return project, task


def script(claude: Path, *results: dict) -> None:
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in results
        ],
    )


def brief(category: str = "bug", outcome: str = "done") -> dict:
    return {"outcome": outcome, "category": category, "brief": BRIEF}


def implemented(outcome: str = "done", **more: str) -> dict:
    own = {"checked": "-", "pages": ""}
    return {"outcome": outcome, "summary": "Fixed it.", **own, **NOT_ESCALATING, **more}


SUITE = {"outcome": "passed", "summary": "No test failed."}
NOT_RUN = {"outcome": "not_run", "summary": "The suite could not be run."}
DESCRIBED = {"description": "## Summary\nThe crash is gone."}


def reviewed(verdict: str = "clean", *found: dict, **more: str) -> dict:
    """The output of the review of `small` and `trivial`: every field is required. A `fix`
    verdict with no findings given has one that blocks."""
    listed = list(found) or ([finding()] if verdict == "fix" else [])
    output = {
        "verdict": verdict,
        "findings": listed,
        "tidy_ups": "none",
        "brief": "" if verdict == "clean" else "#1 lib/total.kt:7 adds twice.",
        "page_check": "not_needed",
        "head": "0" * 40,
        "note": "",
        "questions": "",
    }
    return {**output, **more}


def page_checked(verdict: str = "clean", *found: dict, **more: str) -> dict:
    """The output of a Page check."""
    listed = list(found) or ([finding(title="The button is hidden")] if verdict == "fix" else [])
    output = {
        "findings": listed,
        "verdict": verdict,
        "pages": "seen",
        "unseen": "",
        "brief": "" if verdict == "clean" else "#1 The button is hidden at phone size.",
        "checked": "Pressed every control.",
    }
    return {**output, **more}


def fixed(outcome: str = "fixed", pages: str = "") -> dict:
    return {"outcome": outcome, "summary": "Fixed parse().", "questions": "", "pages": pages}


def tidied(*answers: tuple[int, str]) -> dict:
    return {"answers": [{"number": n, "result": r, "reason": ""} for n, r in answers]}


def at_a_gate(client: TestClient, run_id: int) -> dict:
    deadline = time.monotonic() + 20
    while get_run(client, run_id)["state"] != "at_gate":
        client.app.state.runs.look()
        assert time.monotonic() < deadline, get_run(client, run_id)
        time.sleep(0.05)
    return get_run(client, run_id)


def answer(client: TestClient, run_id: int, text: str) -> None:
    response = client.post(f"/api/runs/{run_id}/answer", json={"answer": text})
    assert response.status_code == 200, response.text


def took(run: dict) -> dict[str, str]:
    return {s["key"]: s["state"] for s in run["steps"]}


def kinds(github: FakeGitHub) -> list[str]:
    return [write[0] for write in github.writes]


def commits_in(
    client: TestClient, git: FakeGit, monkeypatch: pytest.MonkeyPatch, *keys: str
) -> None:
    """The Agent commits in the Steps of these keys and in no others."""
    launch = client.app.state.runs.launch

    def launching(to_start, **kwargs):
        git.agent_commits = to_start.step.key in keys
        return launch(to_start, **kwargs)

    monkeypatch.setattr(client.app.state.runs, "launch", launching)


def a_run_of(
    name: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    results: list[dict],
    *,
    allowed: bool,
) -> dict:
    """The Workflow `name` run to its end, scripted to return `results` in turn."""
    git.commits_on_add = True
    github.add_repo(REPO)
    project, task = installed(client, github, tmp_path, workflows, name)
    if allowed:
        updated(client, project["id"], merge_without_you=True)
        tick_all(client, project["id"])
        assert assess(client, task["id"], effort=name).status_code == 200
    script(claude, *results)
    run = dispatched(client, task["id"], name, approved_text("It crashes", "Help."))
    if name == "small":
        at_a_gate(client, run["id"])
        answer(client, run["id"], "go")
    return finished(client, run["id"])


def prompt_of(call: dict) -> str:
    return call["stdin"] + " ".join(call["argv"])
