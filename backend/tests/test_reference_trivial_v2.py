"""The reference trivial.yaml as a version 2 file (T-910, ADR-0063): the path it takes for each
outcome the version 1 file branched on, the Steps it Skips and the Notification it sends.
"""

import re
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from reference_helpers import (
    DESCRIBED,
    NOT_RUN,
    REPO,
    SKILLS,
    SUITE,
    a_run_of,
    commits_in,
    fixed,
    implemented,
    installed,
    kinds,
    prompt_of,
    reviewed,
    took,
)
from run_helpers import approved_text, dispatched, finished
from test_asking import reply
from test_run_notifications import sent
from test_tasks import make_task
from test_web_push import register
from track_helpers import assess, set_track
from workflow_helpers import write_workflow
from worktree_helpers import switched_on, updated

from cdeck.workflows import starting_points

MERGED = (
    "Implement done, review clean, full test suite passed. Merged, or waiting for your review "
    "if the Project doesn't let Runs merge."
)


@pytest.fixture
def trivial(
    client: TestClient, git: FakeGit, workflows: Path, claude: Path, tmp_path: Path
) -> dict:
    """The shipped trivial.yaml in place, with a Task of a Project that has Parallel Sessions on."""
    register(client)
    project = switched_on(client, git, tmp_path)
    text = (starting_points.TEMPLATES / "trivial.yaml").read_text()
    text = text.replace("projects: [cdeck]", f"projects: [{project['name']}]")
    write_workflow(workflows, "trivial", text)
    return make_task(client, project["id"])


def run_with(client: TestClient, claude: Path, task: dict, *outputs: dict) -> dict:
    stand_in_claude.script(
        claude,
        sequence=[{}] * len(stand_in_claude.calls(claude))
        + [
            {"lines": [stand_in_claude.init([]), stand_in_claude.result(output)]}
            for output in outputs
        ],
    )
    run = finished(client, dispatched(client, task["id"], "trivial")["id"], timeout=90)
    if run["state"] == "asking":  # carry on without answering
        reply(client, run, "carry_on")
        run = finished(client, run["id"])
    return run


def shape(run: dict) -> list[tuple[str, int | None, str]]:
    return [(s["key"], s["pass_number"], s["state"]) for s in run["steps"]]


def test_a_clean_review_and_a_passed_suite_reach_the_merge_step_and_its_notification(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    run = run_with(client, claude, trivial, implemented(), reviewed(), SUITE, DESCRIBED)

    assert run["state"] == "completed"
    assert shape(run) == [
        ("implement", None, "succeeded"),
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "skipped"),
        ("suite", None, "succeeded"),
        ("describe", None, "succeeded"),
        ("merge", None, "skipped"),  # the Project does not let Runs merge
        ("report-merged", None, "succeeded"),
    ]
    assert [m["text"] for m in sent(push_sender)] == [MERGED]


def test_a_fix_verdict_is_fixed_and_the_second_pass_confirms_it(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    run = run_with(
        client,
        claude,
        trivial,
        implemented(),
        reviewed("fix", brief="change x"),
        fixed(),
        reviewed(),
        SUITE,
        DESCRIBED,
    )

    assert run["state"] == "completed"
    assert shape(run)[1:8] == [
        ("polish", None, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "skipped"),
        ("suite", None, "succeeded"),
        ("describe", None, "succeeded"),
    ]
    prompts = [call["stdin"] for call in stand_in_claude.calls(claude)]
    assert "Pass 2 of the review" in prompts[3]
    assert "change x" in prompts[3] and "Fixed parse()." in prompts[3]
    assert [m["text"] for m in sent(push_sender)] == [MERGED]


def test_a_fix_verdict_in_pass_2_runs_the_fixer_again_and_nothing_is_merged(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    # The one change from the version 1 file, which stopped after the recheck.
    run = run_with(
        client,
        claude,
        trivial,
        implemented(),
        reviewed("fix", brief="a"),
        fixed(),
        reviewed("fix", brief="b"),
        fixed(),
    )

    assert run["state"] == "completed"
    assert shape(run)[2:] == [
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "succeeded"),
        ("suite", None, "skipped"),
        ("describe", None, "skipped"),
        ("merge", None, "skipped"),
        ("report-merged", None, "skipped"),
    ]
    assert run["steps"][1]["output"] == {"pass": 2, "met": False}
    assert [m["text"] for m in sent(push_sender)] == [
        "Implement done, review fix after 2 Passes. Nothing was merged: "
        "finish it in a Session on this Task."
    ]


def test_a_review_waiting_on_decisions_merges_nothing_and_says_so(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    run = run_with(client, claude, trivial, implemented(), reviewed("needs_info"))

    assert run["state"] == "completed"
    assert [(k, s) for k, _, s in shape(run)] == [
        ("implement", "succeeded"),
        ("polish", "succeeded"),
        ("review", "succeeded"),
        ("fix", "skipped"),
        ("suite", "skipped"),
        ("describe", "skipped"),
        ("merge", "skipped"),
        ("report-merged", "skipped"),
    ]
    assert [m["text"] for m in sent(push_sender)][-1:] == [
        "Implement done, but the review waits on your decisions. Nothing was merged: "
        "finish it in a Session on this Task."
    ]


def test_a_failed_suite_merges_nothing(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    run = run_with(
        client, claude, trivial, implemented(), reviewed(), {**SUITE, "outcome": "failed"}
    )

    assert run["state"] == "completed"
    assert shape(run)[-4:] == [
        ("suite", None, "succeeded"),
        ("describe", None, "skipped"),
        ("merge", None, "skipped"),
        ("report-merged", None, "skipped"),
    ]
    assert [m["text"] for m in sent(push_sender)] == [
        "Implement done, review clean, full test suite failed. Nothing was merged: it needs you."
    ]


def test_a_suite_that_was_not_run_fails_the_run(
    client: TestClient,
    claude: Path,
    trivial: dict,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    run = run_with(client, claude, trivial, implemented(), reviewed(), NOT_RUN)

    assert run["state"] == "failed"
    assert shape(run)[-1] == ("suite", None, "failed")
    assert run["steps"][-1]["failure_reason"] == "fails_on"
    [message] = sent(push_sender)
    assert message["body"].startswith("The Run failed: ")
    assert github.writes == []


@pytest.mark.parametrize("outcome", ["blocked", "needs_info"])
def test_an_implement_that_is_not_done_stops_the_run_with_its_notification(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender, outcome: str
) -> None:
    run = run_with(client, claude, trivial, implemented(outcome))

    assert run["state"] == "completed"
    assert shape(run)[0] == ("implement", None, "succeeded")
    assert {s for _, _, s in shape(run)[1:]} == {"skipped"}
    assert [m["text"] for m in sent(push_sender)][-1:] == [
        f"Implement {outcome}. Check the result on the Run page."
    ]


def test_an_escalate_that_leaves_the_track_sends_the_guards_notification(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    # An escalate that changes the Track is assessed first: test_track_workflows.py has those.
    assess(client, trivial["id"], effort="small")
    set_track(client, trivial["id"], "small")
    escalating = {**implemented("escalate"), "effort": "small", "reason": "Not smaller."}

    run = run_with(client, claude, trivial, escalating)

    assert run["state"] == "completed"
    assert {s for _, _, s in shape(run)[1:]} == {"skipped"}
    assert [m["text"] for m in sent(push_sender)][-1:] == [
        "Implement escalate. Check the result on the Run page."
    ]


def test_a_clean_pass_2_followed_by_a_failed_suite_merges_nothing_and_says_it_needs_you(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    results = [
        implemented(),
        reviewed("fix"),
        fixed(),
        reviewed(),
        {**SUITE, "outcome": "failed"},
    ]

    run = run_with(client, claude, trivial, *results)

    assert run["state"] == "completed"
    assert shape(run)[-4:] == [
        ("suite", None, "succeeded"),
        ("describe", None, "skipped"),
        ("merge", None, "skipped"),
        ("report-merged", None, "skipped"),
    ]
    assert [m["text"] for m in sent(push_sender)] == [
        "Implement done, review clean, full test suite failed. Nothing was merged: it needs you."
    ]


def test_a_pass_2_review_that_needs_info_carried_on_unanswered_says_it_waits_on_you(
    client: TestClient, claude: Path, trivial: dict, push_sender: FakePushSender
) -> None:
    results = [implemented(), reviewed("fix"), fixed(), reviewed("needs_info")]

    run = run_with(client, claude, trivial, *results)

    assert run["state"] == "completed"
    assert [(k, p) for k, p, _ in shape(run) if k == "review"] == [("review", 1), ("review", 2)]
    assert {
        s for k, _, s in shape(run) if k in ("suite", "describe", "merge", "report-merged")
    } == {"skipped"}
    assert [m["text"] for m in sent(push_sender)][-1:] == [
        "Implement done, but the review waits on your decisions. Nothing was merged: "
        "finish it in a Session on this Task."
    ]


@pytest.mark.parametrize("with_fix", [False, True])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_with_the_switch_on_a_passed_suite_merges_the_pull_request(
    with_fix: bool,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    review = [reviewed("fix"), fixed(), reviewed()] if with_fix else [reviewed()]
    results = [implemented(), *review, SUITE, DESCRIBED]

    done = a_run_of(
        "trivial", client, git, github, tmp_path, workflows, claude, results, allowed=True
    )

    assert done["state"] == "completed", done
    assert (took(done)["merge"], took(done)["report-merged"]) == ("succeeded", "succeeded")
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    assert github.writes[0][-1] == f"Closes #1\n\n{DESCRIBED['description']}"
    describe = prompt_of(stand_in_claude.calls(claude)[-1])
    told = ["Fixed it.", reviewed()["judgement"], SUITE["summary"]]
    if with_fix:
        told.append("Fixed parse().")
    assert [t for t in told if t not in describe] == []
    assert ("Fixed parse()." in describe) == with_fix


@pytest.mark.parametrize("with_fix", [False, True])
@pytest.mark.usefixtures("no_ci_is_found_at_once")
def test_a_failed_description_still_merges_with_the_summaries_of_what_changed_the_branch(
    with_fix: bool,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    git.commits_on_add = True
    commits_in(client, git, monkeypatch, "implement", "fix")
    github.add_repo(REPO)
    project, task = installed(client, github, tmp_path, workflows, "trivial")
    updated(client, project["id"], merge_without_you=True)
    review = [reviewed("fix"), fixed(), reviewed()] if with_fix else [reviewed()]
    failing = stand_in_claude.result(subtype="error_during_execution", is_error=True)
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), end]}
            for end in [
                *map(stand_in_claude.result, [implemented(), *review, SUITE]),
                failing,
            ]
        ],
    )
    run = dispatched(client, task["id"], "trivial", approved_text("It crashes", "Help."))

    done = finished(client, run["id"])

    assert done["state"] == "completed", done
    assert (took(done)["describe"], took(done)["merge"]) == ("failed", "succeeded")
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    summaries = ["Fixed it.", "Fixed parse()."] if with_fix else ["Fixed it."]
    assert github.writes[0][-1] == "\n\n".join(["Closes #1", *summaries])


def test_the_shipped_file_is_version_2_and_names_its_changes_in_its_head_comment() -> None:
    text = (starting_points.TEMPLATES / "trivial.yaml").read_text()
    head = re.sub(r"\s+", " ", re.sub(r"^#", "", text.split("version: 2")[0], flags=re.M))

    assert yaml.safe_load(text)["version"] == 2
    assert re.search(r"fixer a second time", head)
    assert "/implement at once" in head and "Copy it to" in head
