"""`docs/workflows/small.yaml` as a version 2 file (T-911, ADR-0063): the path each outcome of the
old file took, as Guards and a Repeat, through the Run seam with the stand-in Agent.
"""

import json
import re
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender, the_message
from fastapi.testclient import TestClient
from reference_helpers import (
    BRIEF,
    DESCRIBED,
    NOT_RUN,
    REPO,
    SKILLS,
    SUITE,
    WORKFLOWS,
    answer,
    at_a_gate,
    brief,
    fixed,
    implemented,
    installed,
    kinds,
    prompt_of,
    reviewed,
    script,
    took,
)
from run_helpers import approved_text, dispatched, finished, retry_run
from test_web_push import register
from worktree_helpers import updated

pytestmark = pytest.mark.usefixtures("no_ci_is_found_at_once")

BODY = ("review", "fix")


def run_of(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    *results: dict,
    gate: str | None = "go",
    merge: bool = True,
) -> dict:
    """The small Workflow run to its end, scripted to return `results` in turn, with `gate` as the
    Answer to its Gate (None where it never gets there)."""
    git.commits_on_add = True
    github.add_repo(REPO)
    project, task = installed(client, github, tmp_path, workflows, "small")
    if merge:
        updated(client, project["id"], merge_without_you=True)
    register(client)
    script(claude, *results)
    run = dispatched(client, task["id"], "small", approved_text("It crashes", "Help."))
    if gate is not None:
        at_a_gate(client, run["id"])
        answer(client, run["id"], gate)
    return finished(client, run["id"])


def assert_skipped(run: dict, *keys: str) -> None:
    assert [k for k in keys if took(run).get(k) != "skipped"] == []


def test_the_file_is_version_2_and_flat() -> None:
    text = yaml.safe_load((WORKFLOWS / "small.yaml").read_text())

    assert text["version"] == 2
    assert text["name"] == "small"
    assert [s["id"] for s in text["steps"]] == [
        "brief",
        "approve",
        "category-ready",
        "relabel-ready",
        "post-brief",
        "implement",
        "polish",
        "suite",
        "describe",
        "merge",
        "report-merged",
    ]
    assert [s["id"] for s in text["steps"][6]["steps"]] == list(BODY)


def test_a_brief_with_questions_carried_on_without_answering_only_notifies(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    git.commits_on_add = True
    _, task = installed(client, github, tmp_path, workflows, "small")
    register(client)
    script(claude, brief(outcome="needs_info"))
    run = dispatched(client, task["id"], "small", approved_text("It crashes", "Help."))
    asking = finished(client, run["id"])
    response = client.post(
        f"/api/runs/{asking['id']}/asking",
        json={"attempt_id": asking["asking"]["attempt_id"], "choice": "carry_on"},
    )
    assert response.status_code == 200, response.text

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert took(done)["brief"] == "succeeded"
    assert_skipped(
        done, "approve", "implement", "polish", "suite", "describe", "merge", "report-merged"
    )
    assert "The brief has questions" in the_message(push_sender)
    assert github.writes == []


def test_no_at_the_gate_writes_nothing_and_says_so(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    done = run_of(client, git, github, tmp_path, workflows, claude, brief(), gate="no")

    assert done["state"] == "completed"
    assert took(done)["approve"] == "succeeded"
    assert_skipped(
        done, "relabel-ready", "post-brief", "implement", "polish", "suite", "describe", "merge"
    )
    assert "nothing was noted or implemented" in the_message(push_sender)
    assert len(stand_in_claude.calls(claude)) == 1
    assert github.writes == []


@pytest.mark.parametrize("outcome", ["blocked", "needs_info"])
def test_work_that_is_not_done_only_notifies(
    outcome: str,
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    results = [brief(), implemented(outcome)]
    asking = run_of(client, git, github, tmp_path, workflows, claude, *results)
    if outcome == "needs_info":
        assert asking["state"] == "asking"
        response = client.post(
            f"/api/runs/{asking['id']}/asking",
            json={"attempt_id": asking["asking"]["attempt_id"], "choice": "carry_on"},
        )
        assert response.status_code == 200, response.text
        asking = finished(client, asking["id"])

    assert asking["state"] == "completed"
    assert_skipped(asking, "polish", "suite", "describe", "merge", "report-merged")
    assert f"Implement {outcome}. Check the result on the Run page." in the_message(push_sender)
    assert github.writes == []


def test_a_clean_review_in_pass_1_skips_the_fix_and_merges(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    results = [brief(), implemented(), reviewed(), SUITE, DESCRIBED]

    done = run_of(client, git, github, tmp_path, workflows, claude, *results)

    assert done["state"] == "completed", done
    state = took(done)
    assert [state[k] for k in ("polish", "review", "suite", "merge", "report-merged")] == [
        "succeeded"
    ] * 5
    assert state["describe"] == "succeeded"
    assert state["fix"] == "skipped"
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    assert github.writes[0][-1] == f"Closes #1\n\n{DESCRIBED['description']}"
    _, _implement, review, _suite, describe = stand_in_claude.calls(claude)
    for told in ("Fixed it.", reviewed()["judgement"], SUITE["summary"]):
        assert told in prompt_of(describe)
    assert "Pass 1" in prompt_of(review)
    assert BRIEF in prompt_of(review)
    assert "{{" not in prompt_of(review)
    assert "full test suite passed" in the_message(push_sender)


def test_a_clean_run_with_the_switch_off_skips_the_merge_and_still_reports(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    results = [brief(), implemented(), reviewed(), SUITE, DESCRIBED]

    done = run_of(client, git, github, tmp_path, workflows, claude, *results, merge=False)

    assert took(done)["describe"] == "succeeded"
    assert (took(done)["merge"], took(done)["report-merged"]) == ("skipped", "succeeded")
    assert github.writes == []


def test_a_failed_suite_merges_nothing_and_says_so(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    results = [brief(), implemented(), reviewed(), {"outcome": "failed", "summary": "It broke."}]

    done = run_of(client, git, github, tmp_path, workflows, claude, *results)

    assert done["state"] == "completed", done
    assert_skipped(done, "describe", "merge", "report-merged")
    message = the_message(push_sender)
    assert "full test suite failed" in message
    assert "Nothing was merged" in message
    assert github.writes == []


def test_a_suite_that_was_not_run_fails_the_run_and_a_retry_of_it_merges(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    results = [brief(), implemented(), reviewed(), NOT_RUN]

    failed = run_of(client, git, github, tmp_path, workflows, claude, *results)

    assert failed["state"] == "failed", failed
    suite = next(s for s in failed["steps"] if s["key"] == "suite")
    assert (suite["state"], suite["failure_reason"]) == ("failed", "fails_on")
    assert not {"merge", "report-merged"} & set(took(failed))
    body = json.loads(push_sender.sent[-1][1])["body"]
    assert body.startswith("The Run failed: ")
    assert github.writes == []

    again = [
        {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
        for r in (SUITE, DESCRIBED)
    ]
    stand_in_claude.script(claude, sequence=[{}] * len(stand_in_claude.calls(claude)) + again)
    approved = client.get(f"/api/runs/{failed['id']}/text").json()  # now with the brief's Note
    response = retry_run(client, failed["id"], {"from_step": "suite", "approved": approved})
    assert response.status_code == 200, response.text
    done = finished(client, failed["id"])

    assert done["state"] == "completed", done
    assert (took(done)["merge"], took(done)["report-merged"]) == ("succeeded", "succeeded")
    assert kinds(github) == ["create_ready_pull_request", "merge"]


def test_a_fix_review_fixes_on_the_brief_and_reviews_the_fix_in_pass_2_then_merges(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    fix_brief = "Fix the off-by-one in parse()."
    results = [
        brief(),
        implemented(),
        reviewed("fix", brief=fix_brief),
        fixed(),
        reviewed("clean"),
        SUITE,
        DESCRIBED,
    ]

    done = run_of(client, git, github, tmp_path, workflows, claude, *results)

    assert done["state"] == "completed", done
    assert took(done)["merge"] == "succeeded"
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    assert github.writes[0][-1] == f"Closes #1\n\n{DESCRIBED['description']}"
    describe = prompt_of(stand_in_claude.calls(claude)[-1])
    for told in ("Fixed it.", reviewed()["judgement"], "Fixed parse().", SUITE["summary"]):
        assert told in describe
    review_1, fix, review_2 = (c for c in stand_in_claude.calls(claude)[2:5])
    assert fix_brief in prompt_of(fix)
    assert BRIEF not in prompt_of(fix)
    assert "Pass 1" in prompt_of(review_1)
    assert "Pass 2" in prompt_of(review_2)
    assert fix_brief in prompt_of(review_2)
    assert "Fixed parse()." in prompt_of(review_2)
    assert BRIEF in prompt_of(review_2)
    assert "It crashes" in prompt_of(review_2)
    assert "review clean" in the_message(push_sender)


def test_a_review_still_saying_fix_in_pass_2_runs_the_fixer_again_and_merges_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    results = [
        brief(),
        implemented(),
        reviewed("fix"),
        fixed("partial"),
        reviewed("fix", brief="The second item is still wrong."),
        fixed(),
    ]

    done = run_of(client, git, github, tmp_path, workflows, claude, *results)

    assert done["state"] == "completed", done
    assert [(s["key"], s["pass_number"]) for s in done["steps"] if s["key"] == "fix"] == [
        ("fix", 1),
        ("fix", 2),
    ]
    assert_skipped(done, "suite", "describe", "merge", "report-merged")
    assert len(stand_in_claude.calls(claude)) == 6  # no suite
    message = the_message(push_sender)
    assert "review fix after 2 Passes" in message
    assert "finish it in a Session" in message
    assert github.writes == []


def test_a_review_that_needs_info_makes_the_run_asking_then_carrying_on_only_notifies(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    questions = "Is 0 valid? Recommended: yes."
    asking = run_of(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        brief(),
        implemented(),
        reviewed("needs_info", questions=questions),
    )
    assert asking["state"] == "asking"
    assert asking["asking"]["step_key"] == "review"
    assert questions in str(asking["asking"])

    response = client.post(
        f"/api/runs/{asking['id']}/asking",
        json={"attempt_id": asking["asking"]["attempt_id"], "choice": "carry_on"},
    )
    assert response.status_code == 200, response.text
    done = finished(client, asking["id"])

    assert done["state"] == "completed"
    assert_skipped(done, "fix", "suite", "describe", "merge", "report-merged")
    message = the_message(push_sender)
    assert "waits on your decisions" in message
    assert questions not in message
    assert github.writes == []


def test_a_clean_pass_2_followed_by_a_failed_suite_merges_nothing_and_says_it_needs_you(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    results = [
        brief(),
        implemented(),
        reviewed("fix"),
        fixed(),
        reviewed(),
        {**SUITE, "outcome": "failed"},
    ]

    done = run_of(client, git, github, tmp_path, workflows, claude, *results)

    assert done["state"] == "completed", done
    assert_skipped(done, "describe", "merge", "report-merged")
    assert the_message(push_sender) == (
        "Implement done, review clean, full test suite failed. Nothing was merged: it needs you."
    )
    assert github.writes == []


def test_a_pass_2_review_that_needs_info_carried_on_unanswered_says_it_waits_on_you(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    asking = run_of(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        brief(),
        implemented(),
        reviewed("fix"),
        fixed(),
        reviewed("needs_info", questions="Is 0 valid? Recommended: yes."),
    )
    assert asking["state"] == "asking"
    assert asking["asking"]["step_key"] == "review"
    response = client.post(
        f"/api/runs/{asking['id']}/asking",
        json={"attempt_id": asking["asking"]["attempt_id"], "choice": "carry_on"},
    )
    assert response.status_code == 200, response.text

    done = finished(client, asking["id"])

    assert done["state"] == "completed"
    assert_skipped(done, "suite", "describe", "merge", "report-merged")
    assert the_message(push_sender) == (
        "Implement done, but the review waits on your decisions. Nothing was merged: "
        "finish it in a Session on this Task."
    )
    assert github.writes == []


def test_a_fix_that_needs_info_makes_the_run_asking(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    asking = {"outcome": "needs_info", "summary": "-", "questions": "Which one? Recommended: A."}

    done = run_of(
        client,
        git,
        github,
        tmp_path,
        workflows,
        claude,
        brief(),
        implemented(),
        reviewed("fix"),
        asking,
    )

    assert done["state"] == "asking"
    assert done["asking"]["step_key"] == "fix"


def test_the_review_is_the_read_only_orchestrator_and_the_fixer_works_from_the_brief_alone() -> (
    None
):
    body = yaml.safe_load((WORKFLOWS / "small.yaml").read_text())["steps"][6]["steps"]
    review, fix = body

    assert review["skill"] == "mattpocock-skills:code-review"
    assert review["changes_files"] is False
    assert review["limits"] == {"minutes": 30, "usd": 5}
    assert review["ask"] == {"when": {"verdict": ["needs_info"]}, "questions": "questions"}
    assert "assess" not in review
    refs = re.findall(r"{{ *([^}]*?) *}}", review["prompt"])
    assert {"task", "brief.brief", "polish.pass", "review.brief", "fix.summary"} <= set(refs)
    assert re.findall(r"{{ *([^}]*?) *}}", fix["prompt"]) == ["parallel_work", "review.brief"]
