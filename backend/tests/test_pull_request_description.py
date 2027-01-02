"""The default description of a Task's Pull request: what a step marked `pull_request` wrote, and
without one the summaries of the steps that changed the branch. Through the HTTP API with the fake
GitHub, the fake git and the stand-in Agent, on Projects with nothing of this repository's layout.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from run_helpers import approved_text, dispatched, get_run, retry_run, wait_for_calls
from sqlmodel import Session
from test_combine_steps import ended, step_of
from test_creating_task_steps import ITEMS
from test_delegate_steps import CHILD, children_of, delegating
from test_gate_steps import answer
from test_join_steps import JOIN, output_of, settle
from test_projects import make_project
from test_sync import REPO
from test_tasks import board
from test_workflow_error_location import validate
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.board.models import Task
from cdeck.board.pull_request_body import default_body
from cdeck.workflows.describing import changed_branch
from cdeck.workflows.models import Attempt, Run, Step

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

TEXT = "## Summary\nThe crash is gone.\n\n## Evidence\nTests passed."


def agent(key: str, *, reads_only: bool = False, field: str = "summary", extra: str = "") -> str:
    return (
        f"  - id: {key}\n    type: agent\n    prompt: Do {key}.\n"
        + ("    changes_files: false\n" if reads_only else "")
        + "    output:\n      type: object\n"
        + f"      required: [{field}]\n      properties:\n"
        + f"        {field}: {{type: string}}\n"
        + extra
    )


HEAD = "version: 1\nprojects: [alpha]\nsteps:\n"
DESCRIBE = agent(
    "describe", reads_only=True, field="text", extra="    pull_request: {body: text}\n"
)
HOLD = '  - {id: hold, type: gate, message: "Merge it?", answers: [go]}\n'
MERGE = "  - {id: merge, type: merge}\n"
# The suite says nothing of `changes_files`, though it changes nothing.
FULL = (
    HEAD
    + agent("build")
    + agent("review", reads_only=True)
    + agent("fix")
    + agent("suite")
    + DESCRIBE
    + HOLD
    + MERGE
)
WORKED = [
    {"summary": "Built it."},
    {"summary": "Review: one bug."},
    {"summary": "Fixed 1 of 1."},
    {"summary": "Suite report: all passed."},
]
FALLBACK = "Built it.\n\nFixed 1 of 1."
MOVERS = ("build", "fix")


def said(output: dict | None = None, **more: object) -> dict:
    return {"lines": [stand_in_claude.init(), stand_in_claude.result(output, **more)]}


def play(claude: Path, *calls: dict) -> None:
    """What the stand-in Agent does at each call from now on."""
    (claude / "calls.jsonl").unlink(missing_ok=True)
    stand_in_claude.script(claude, sequence=list(calls))


@pytest.fixture
def moving(client: TestClient, git: FakeGit, monkeypatch: pytest.MonkeyPatch) -> Callable:
    """Say which Steps move the Task's branch: an Agent commits in these and in no others."""
    movers: set[str] = set()
    launch = client.app.state.runs.launch

    def launching(to_start, **kwargs):
        git.agent_commits = to_start.step.key in movers
        return launch(to_start, **kwargs)

    monkeypatch.setattr(client.app.state.runs, "launch", launching)

    def set_movers(*keys: str) -> None:
        movers.clear()
        movers.update(keys)

    set_movers(*MOVERS)
    return set_movers


@pytest.fixture
def linked(client: TestClient, project: dict, github: FakeGitHub) -> dict:
    """A Linked Task of Issue 5, in a Project that lets Runs merge without you."""
    github.add_repo(REPO)
    updated(client, project["id"], merge_without_you=True)
    github.open_issue(REPO, 5, "It crashes", "Help.")
    sync_and_take_on(client, project["id"])
    found = board(client, project["id"])
    [task] = [t for t in found["next"] + found["later"] if t["issue_number"] == 5]
    return task


def run_flow(
    client: TestClient, task: dict, workflows: Path, text: str, name: str = "flow"
) -> dict:
    write_workflow(workflows, name, text)
    approved = approved_text("It crashes", "Help.") if task["issue_number"] else None
    return dispatched(client, task["id"], name, approved)


def shown(client: TestClient, task: dict) -> str:
    """The description the Pull request section and the Merge dialog are filled with."""
    pull_request = client.get(f"/api/tasks/{task['id']}/pull-request")
    merge = client.get(f"/api/tasks/{task['id']}/merge")
    assert pull_request.status_code == merge.status_code == 200, pull_request.text + merge.text
    assert pull_request.json()["body"] == merge.json()["body"]
    return merge.json()["body"]


def opened_with(github: FakeGitHub) -> str:
    [(_, _, _, _, body)] = [w for w in github.writes if w[0] == "create_ready_pull_request"]
    return body


def merged(client: TestClient, run: dict, github: FakeGitHub, task: dict) -> tuple[dict, str]:
    """The Run, held before its Merge step, let go: what was shown there and the Pull request's
    description, which must be the same.
    """
    settle(client, run["id"], "at_gate")
    before = shown(client, task)
    assert answer(client, run["id"], "go").status_code == 200
    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    assert opened_with(github) == before
    return done, before


# --- the written description ------------------------------------------------------------------


def test_the_pull_request_is_opened_with_what_the_description_step_wrote(
    client: TestClient,
    linked: dict,
    github: FakeGitHub,
    workflows: Path,
    claude: Path,
    moving: Callable,
) -> None:
    play(claude, *map(said, WORKED), said({"text": f"\n{TEXT}\n  "}))
    run = run_flow(client, linked, workflows, FULL)

    _, body = merged(client, run, github, linked)

    assert body == f"Closes #5\n\n{TEXT}"


@pytest.mark.parametrize(
    ("call", "reason"),
    [
        (said(subtype="error_during_execution", is_error=True), "error_result"),
        (said({"nothing": 1}), "output_not_matching_schema"),
        (said({"text": " \n "}), "description_empty"),
        (said(subtype="error_max_budget_usd", is_error=True), "spend_limit"),
    ],
    ids=["error", "invalid", "blank", "limit"],
)
def test_a_failed_description_step_lets_the_run_merge_with_the_fallback(
    client: TestClient,
    linked: dict,
    github: FakeGitHub,
    workflows: Path,
    claude: Path,
    moving: Callable,
    monkeypatch: pytest.MonkeyPatch,
    call: dict,
    reason: str,
) -> None:
    notified: list[str] = []
    notify = client.app.state.runs._notify

    def noting(event, *args, **kwargs):
        notified.append(event)
        return notify(event, *args, **kwargs)

    monkeypatch.setattr(client.app.state.runs, "_notify", noting)
    play(claude, *map(said, WORKED), call)
    run = run_flow(client, linked, workflows, FULL)

    done, body = merged(client, run, github, linked)

    assert body == f"Closes #5\n\n{FALLBACK}"
    step = step_of(done, "describe")
    assert (step["state"], step["failure_reason"]) == ("failed", reason), step
    assert step["failure_message"].endswith("The Run went on without it.")
    assert step["can_accept"] is False
    assert "failed" not in notified


def test_a_retry_of_a_run_that_then_failed_at_the_merge_retries_the_merge(
    client: TestClient,
    linked: dict,
    github: FakeGitHub,
    git: FakeGit,
    workflows: Path,
    claude: Path,
    moving: Callable,
) -> None:
    play(claude, *map(said, WORKED), said({"text": ""}))
    git.push_failure = "no route to host"
    run = run_flow(client, linked, workflows, FULL)
    settle(client, run["id"], "at_gate")
    answer(client, run["id"], "go")
    failed = ended(client, run["id"])
    assert failed["state"] == "failed", failed
    assert step_of(failed, "merge")["failure_reason"] == "merge_push_failed"

    git.push_failure = None
    body = {"approved": approved_text("It crashes", "Help.")}
    response = retry_run(client, run["id"], body)
    assert response.status_code == 200, response.text
    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert step_of(done, "describe")["state"] == "failed"
    assert len(step_of(done, "describe")["attempts"]) == 1
    assert len(stand_in_claude.calls(claude)) == 5


def test_a_description_step_that_is_a_runs_first_lets_it_go_on(
    client: TestClient,
    linked: dict,
    workflows: Path,
    claude: Path,
    moving: Callable,
) -> None:
    play(claude, said({"text": ""}), said({"summary": "Built it."}))

    done = ended(
        client, run_flow(client, linked, workflows, HEAD + DESCRIBE + agent("build"))["id"]
    )

    assert done["state"] == "completed", done
    assert [(s["key"], s["state"]) for s in done["steps"]] == [
        ("describe", "failed"),
        ("build", "succeeded"),
    ]


def test_a_cancel_while_the_description_is_written_ends_the_run(
    client: TestClient,
    linked: dict,
    workflows: Path,
    claude: Path,
    moving: Callable,
) -> None:
    play(claude, {"lines": [stand_in_claude.init()], "hang": True})
    run = run_flow(client, linked, workflows, HEAD + DESCRIBE + agent("build"))
    wait_for_calls(claude, 1)

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    done = ended(client, run["id"])
    assert done["state"] == "cancelled"
    assert [s["key"] for s in done["steps"]] == ["describe"]


# --- staleness --------------------------------------------------------------------------------


def test_the_description_counts_until_a_later_step_moves_the_branch(
    client: TestClient,
    linked: dict,
    workflows: Path,
    claude: Path,
    moving: Callable,
) -> None:
    moving("build", "more")
    play(claude, said({"summary": "Built it."}), said({"text": TEXT}))
    ended(client, run_flow(client, linked, workflows, HEAD + agent("build") + DESCRIBE)["id"])
    assert shown_body(client, linked) == f"Closes #5\n\n{TEXT}"

    play(claude, said({"summary": "Suite report."}))
    ended(client, run_flow(client, linked, workflows, HEAD + agent("suite"), "suite")["id"])
    assert shown_body(client, linked) == f"Closes #5\n\n{TEXT}"

    play(claude, said({"summary": "Added more."}))
    ended(client, run_flow(client, linked, workflows, HEAD + agent("more"), "more")["id"])
    assert shown_body(client, linked) == "Closes #5\n\nBuilt it.\n\nAdded more."

    play(claude, said({"text": "Newer."}))
    ended(client, run_flow(client, linked, workflows, HEAD + DESCRIBE, "again")["id"])
    assert shown_body(client, linked) == "Closes #5\n\nNewer."


def shown_body(client: TestClient, task: dict) -> str:
    response = client.get(f"/api/tasks/{task['id']}/pull-request")
    assert response.status_code == 200, response.text
    return response.json()["body"]


# --- without a description step ---------------------------------------------------------------


@pytest.mark.parametrize("last", ["suite", "review"])
def test_the_fallback_is_the_summaries_of_the_steps_that_moved_the_branch(
    client: TestClient,
    linked: dict,
    workflows: Path,
    claude: Path,
    moving: Callable,
    last: str,
) -> None:
    text = HEAD + agent("build") + agent("fix") + agent(last, reads_only=last == "review")
    play(
        claude,
        said({"summary": "Built it."}),
        said({"summary": "Fixed 1 of 1."}),
        said({"summary": "A report."}),
    )

    ended(client, run_flow(client, linked, workflows, text)["id"])

    assert shown_body(client, linked) == f"Closes #5\n\n{FALLBACK}"


def test_a_suite_that_fails_its_run_gives_no_report(
    client: TestClient,
    linked: dict,
    workflows: Path,
    claude: Path,
    moving: Callable,
) -> None:
    suite = agent("suite", extra="    fails_on: {summary: [broken]}\n")
    play(claude, said({"summary": "Built it."}), said({"summary": "broken"}))

    done = ended(client, run_flow(client, linked, workflows, HEAD + agent("build") + suite)["id"])

    assert done["state"] == "failed", done
    assert shown_body(client, linked) == "Closes #5\n\nBuilt it."


# --- a Workflow that ends in a description, with a branch before it ----------------------------

DESIGN = (
    HEAD
    + agent("build")
    + """\
  - id: review
    type: agent
    changes_files: false
    prompt: Review it.
    output:
      type: object
      required: [verdict, findings]
      properties:
        verdict: {type: string, enum: [clean, fix]}
        findings: {type: string}
  - id: split
    type: condition
    value: review.verdict
    cases:
      fix:
"""
    + """\
        - id: polish
          type: agent
          prompt: Do polish.
          output:
            type: object
            required: [summary]
            properties:
              summary: {type: string}
    otherwise: []
"""
    + DESCRIBE
)


@pytest.mark.parametrize("verdict", ["clean", "fix"])
def test_a_workflow_with_a_branch_and_no_merge_gives_the_full_description(
    client: TestClient,
    linked: dict,
    workflows: Path,
    claude: Path,
    moving: Callable,
    verdict: str,
) -> None:
    moving("build", "polish")
    polished = [said({"summary": "Polished."})] if verdict == "fix" else []
    play(
        claude,
        said({"summary": "Built it."}),
        said({"verdict": verdict, "findings": "-"}),
        *polished,
        said({"text": TEXT}),
    )

    done = ended(client, run_flow(client, linked, workflows, DESIGN)["id"])

    assert done["state"] == "completed", done
    assert shown_body(client, linked) == f"Closes #5\n\n{TEXT}"


# --- validation -------------------------------------------------------------------------------


def describing(*, changes_files: str = "false", body: str = "text", kind: str = "string") -> str:
    return (
        "  - id: describe\n    type: agent\n"
        + (f"    changes_files: {changes_files}\n" if changes_files else "")
        + f"    pull_request: {{body: {body}}}\n"
        + "    output:\n      type: object\n      required: [text]\n"
        + f"      properties:\n        text: {{type: {kind}}}\n"
    )


@pytest.fixture
def alpha(client: TestClient, tmp_path: Path) -> None:
    make_project(client, tmp_path, "beta")


BETA = "version: {version}\nprojects: [beta]\nsteps:\n"


@pytest.mark.parametrize("version", [1, 2])
def test_a_marked_step_is_valid(
    client: TestClient, workflows: Path, alpha: None, version: int
) -> None:
    found = validate(client, workflows, BETA.format(version=version) + describing())

    assert not found["error"], found


@pytest.mark.parametrize(
    ("step", "complaint", "field"),
    [
        (describing(body="nope"), "text field", ["pull_request", "body"]),
        (describing(kind="integer"), "text field", ["pull_request", "body"]),
        (describing(changes_files="true"), "changes_files: false", ["pull_request"]),
        (describing(changes_files=""), "changes_files: false", ["pull_request"]),
    ],
)
def test_a_marked_step_that_breaks_a_rule_is_refused_where_it_does(
    client: TestClient,
    workflows: Path,
    alpha: None,
    step: str,
    complaint: str,
    field: list[str],
) -> None:
    found = validate(client, workflows, BETA.format(version=1) + step)

    assert complaint in found["error"]
    assert found["location"] == {"step": [0], "field": field}


def test_a_model_step_takes_no_mark(client: TestClient, workflows: Path, alpha: None) -> None:
    step = describing(changes_files="").replace("type: agent", "type: model")

    found = validate(client, workflows, BETA.format(version=1) + step)

    assert "pull_request" in found["error"]


def test_no_other_step_may_name_a_marked_steps_fields(
    client: TestClient, workflows: Path, alpha: None
) -> None:
    after = '  - {id: say, type: notify, message: "{{ describe.text }}"}\n'

    found = validate(client, workflows, BETA.format(version=1) + describing() + after)

    assert "describe.text" in found["error"]
    assert found["location"] == {"step": [1], "field": ["message"]}


# --- a Child Run ------------------------------------------------------------------------------

DESCRIBED_CHILD = CHILD + DESCRIBE


@pytest.mark.parametrize("wrote", ["About the child.", ""], ids=["written", "failed"])
def test_a_child_runs_summary_is_its_working_steps(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path, wrote: str
) -> None:
    git.make_repository(tmp_path)
    _, run = delegating(
        client,
        tmp_path,
        workflows,
        claude,
        said({"summary": "built"}),
        said({"text": wrote}),
        after=JOIN,
        plan=ITEMS[:1],
    )
    write_workflow(workflows, "child", DESCRIBED_CHILD)

    answer(client, run["id"], "go")
    at_gate = settle(client, settle(client, run["id"], "at_join")["id"], "at_gate")

    assert output_of(at_gate, "wait") == {"outcome": "completed", "summaries": ["built"]}
    [child] = children_of(client, at_gate)
    assert child["state"] == "completed"


@pytest.mark.parametrize("wrote", ["About the child.", ""], ids=["written", "failed"])
def test_a_child_run_that_committed_nothing_still_fails_at_its_working_step(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path, wrote: str
) -> None:
    git.make_repository(tmp_path)
    git.commits_on_add = False
    _, run = delegating(
        client,
        tmp_path,
        workflows,
        claude,
        said({"summary": "built"}),
        said({"text": wrote}),
        after=JOIN,
        plan=ITEMS[:1],
    )
    write_workflow(workflows, "child", DESCRIBED_CHILD)
    answer(client, run["id"], "go")
    at_join = settle(client, run["id"], "at_join")

    [child] = children_of(client, at_join)
    failed = settle(client, child["id"], "failed")

    step = step_of(failed, "build")
    assert (step["state"], step["failure_reason"]) == ("failed", "nothing_committed")
    assert step_of(failed, "describe")["state"] == ("succeeded" if wrote else "failed")
    assert get_run(client, run["id"])["state"] == "at_join"


def test_a_child_retried_after_its_description_was_written_is_not_described_by_it(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    git.make_repository(tmp_path)
    git.commits_on_add = False
    _, run = delegating(
        client,
        tmp_path,
        workflows,
        claude,
        said({"summary": "nothing yet"}),
        said({"text": "About nothing."}),
        said({"summary": "built at last"}),
        after=JOIN,
        plan=ITEMS[:1],
    )
    write_workflow(workflows, "child", DESCRIBED_CHILD)
    answer(client, run["id"], "go")
    [child] = children_of(client, settle(client, run["id"], "at_join"))
    settle(client, child["id"], "failed")

    git.agent_commits = True
    assert retry_run(client, child["id"]).status_code == 200
    settle(client, child["id"], "completed")

    with Session(client.app.state.engine) as db:
        body = default_body(db, db.get(Task, db.get(Run, child["id"]).task_id))
    assert body.endswith("built at last")
    assert "About nothing." not in body


def test_a_failed_description_step_in_a_repeat_lets_the_repeat_go_on(
    client: TestClient, linked: dict, workflows: Path, claude: Path
) -> None:
    check = agent("check", reads_only=True).replace("{type: string}", "{enum: [ok, bad]}")
    body = "".join(f"    {line}\n" for line in (agent("build") + DESCRIBE + check).splitlines())
    repeat = (
        "  - id: loop\n    type: repeat\n    max: 2\n"
        "    until: {value: check.summary, in: [ok]}\n    steps:\n"
    )
    play(claude, said({"summary": "Built."}), said({"text": " "}), said({"summary": "ok"}))

    run = run_flow(
        client, linked, workflows, (HEAD + repeat + body).replace("version: 1", "version: 2")
    )

    done = settle(client, run["id"], "completed")
    assert step_of(done, "describe")["state"] == "failed"
    assert step_of(done, "check")["state"] == "succeeded"


@pytest.mark.parametrize(("ended_at", "changed"), [("old", False), ("new", True)])
def test_a_step_of_a_branch_since_renamed_changed_it_if_it_ended_at_a_new_commit(
    ended_at: str, changed: bool
) -> None:
    step = Step(
        run_id=1,
        key="suite",
        position=0,
        type="agent",
        definition={"id": "suite", "type": "agent"},
        state="succeeded",
        end_commit=ended_at,
    )
    before = {"refs/heads/main": "base", "refs/heads/cdeck/1-old-title": "old"}
    attempt = Attempt(step_id=1, number=1, directory="", limits={}, refs_before=before)

    found = changed_branch(step, Run(workflow={}), [attempt], "cdeck/1-new-title")

    assert found is changed
