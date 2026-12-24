"""How the GitHub adapter marks a Pull request ready, merges it, and reads what merging needs
(checks, allowed methods), against a stand-in for the `gh` CLI (ADR-0042).
"""

import json
import sys
from pathlib import Path

import pytest

from cdeck.github import Checks, FailedCheck, GhCli, GitHubError, OpenPullRequest

pytestmark = pytest.mark.heavy

# Records each call's arguments and answers with the first answer whose key the call holds.
STAND_IN = f"""#!{sys.executable}
import json, sys
from pathlib import Path

here = Path(__file__).parent
with (here / "calls.jsonl").open("a") as file:
    file.write(json.dumps(sys.argv[1:]) + "\\n")
answers = json.loads((here / "answers.json").read_text())
joined = " ".join(sys.argv[1:])
answer = next((a for key, a in answers.items() if key in joined), {{}})
print(answer.get("stdout", ""))
print(answer.get("stderr", ""), file=sys.stderr)
sys.exit(answer.get("code", 0))
"""

URL = "https://github.com/o/a/pull/3"
HEAD = "a" * 40


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    stand_in = tmp_path / "gh"
    stand_in.write_text(STAND_IN)
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))

    def answer(**by_command: dict) -> None:
        (tmp_path / "answers.json").write_text(json.dumps(by_command))

    def calls() -> list[list[str]]:
        return [json.loads(x) for x in (tmp_path / "calls.jsonl").read_text().splitlines()]

    answer()
    return answer, calls


def test_an_open_pull_request_is_read_with_its_draft_state_base_and_head(gh) -> None:
    answer, calls = gh
    listed = [{"url": URL, "isDraft": True, "baseRefName": "trunk", "headRefOid": HEAD}]
    answer(**{"pr list": {"stdout": json.dumps(listed)}})

    found = GhCli().pull_request("o/a", "cdeck/1-x")

    assert found == OpenPullRequest(URL, True, "trunk", HEAD)
    [call] = calls()
    assert call[call.index("--head") + 1] == "cdeck/1-x"
    assert call[call.index("--state") + 1] == "open"


def test_a_branch_without_an_open_pull_request_reads_as_none(gh) -> None:
    answer, _ = gh
    answer(**{"pr list": {"stdout": "[]"}})

    assert GhCli().pull_request("o/a", "b") is None


def test_the_default_branch_is_asked_of_github(gh) -> None:
    answer, _ = gh
    answer(**{"repo view": {"stdout": "trunk\n"}})

    assert GhCli().default_branch("o/a") == "trunk"


def test_the_methods_a_repository_allows_are_read_in_the_order_they_are_offered(gh) -> None:
    answer, calls = gh
    allowed = {"mergeCommitAllowed": False, "squashMergeAllowed": True, "rebaseMergeAllowed": True}
    answer(**{"repo view": {"stdout": json.dumps(allowed)}})

    assert GhCli().allowed_merge_methods("o/a") == ("squash", "rebase")
    assert "mergeCommitAllowed" in " ".join(calls()[0])


def test_methods_that_are_not_understood_are_a_failure(gh) -> None:
    answer, _ = gh
    answer(**{"repo view": {"stdout": "{}"}})

    with pytest.raises(GitHubError):
        GhCli().allowed_merge_methods("o/a")


def checks_answers(
    runs: list[dict], statuses: list[dict], suites: list[dict] | None = None
) -> dict:
    suites = suites or []
    return {
        "check-suites": {
            "stdout": json.dumps({"total_count": len(suites), "check_suites": suites})
        },
        "check-runs": {"stdout": json.dumps({"total_count": len(runs), "check_runs": runs})},
        "/status": {"stdout": json.dumps({"total_count": len(statuses), "statuses": statuses})},
    }


def done(name: str, conclusion: str) -> dict:
    return {"name": name, "status": "completed", "conclusion": conclusion}


@pytest.mark.parametrize(
    ("runs", "statuses", "expected"),
    [
        ([], [], Checks("none")),
        ([done("build", "success"), done("lint", "skipped")], [], Checks("passed")),
        ([done("build", "success")], [{"context": "ci", "state": "success"}], Checks("passed")),
        ([done("lint", "skipped")], [], Checks("passed", none_succeeded=True)),
        ([done("lint", "neutral")], [], Checks("passed", none_succeeded=True)),
        ([done("lint", "skipped")], [{"context": "ci", "state": "success"}], Checks("passed")),
        ([], [{"context": "ci", "state": "success"}], Checks("passed")),
        ([{"name": "t", "status": "in_progress", "conclusion": None}], [], Checks("running")),
        ([], [{"context": "ci", "state": "pending"}], Checks("running")),
        ([done("build", "failure")], [], Checks("failed", (FailedCheck("build"),))),
        ([done("build", "cancelled")], [], Checks("failed", (FailedCheck("build"),))),
        ([], [{"context": "ci", "state": "error"}], Checks("failed", (FailedCheck("ci"),))),
        (
            [done("build", "failure"), {"name": "t", "status": "queued", "conclusion": None}],
            [],
            Checks("failed", (FailedCheck("build"),), running=True),
        ),
    ],
)
def test_the_checks_of_a_commit_are_none_running_passed_or_failed(
    gh, runs: list[dict], statuses: list[dict], expected: Checks
) -> None:
    answer, calls = gh
    answer(**checks_answers(runs, statuses))

    assert GhCli().checks("o/a", HEAD) == expected

    assert any(f"repos/o/a/commits/{HEAD}/check-runs" in call for call in calls())


def suite(status: str, count: int) -> dict:
    return {"status": status, "latest_check_runs_count": count}


@pytest.mark.parametrize(
    ("runs", "suites", "expected"),
    [
        # Between two jobs, the second of which waits for the first, as GitHub reports it.
        ([done("first", "success")], [suite("in_progress", 1)], Checks("running")),
        ([done("first", "success")], [suite("completed", 1)], Checks("passed")),
        (
            [done("first", "failure")],
            [suite("in_progress", 1)],
            Checks("failed", (FailedCheck("first"),), running=True),
        ),
        # An app that checks nothing here: its suite stays queued and empty.
        ([], [suite("queued", 0)], Checks("none")),
        ([done("first", "success")], [suite("queued", 0)], Checks("passed")),
    ],
)
def test_an_unfinished_suite_is_still_running_unless_it_is_empty(
    gh, runs: list[dict], suites: list[dict], expected: Checks
) -> None:
    answer, _ = gh
    answer(**checks_answers(runs, [], suites))

    assert GhCli().checks("o/a", HEAD) == expected


def test_checks_that_were_not_all_sent_are_a_failure(gh) -> None:
    answer, _ = gh
    answer(
        **{
            "check-runs": {"stdout": json.dumps({"total_count": 150, "check_runs": []})},
            "check-suites": {"stdout": json.dumps({"total_count": 0, "check_suites": []})},
            "/status": {"stdout": json.dumps({"total_count": 0, "statuses": []})},
        }
    )

    with pytest.raises(GitHubError, match="all the checks"):
        GhCli().checks("o/a", HEAD)


def test_a_commit_github_does_not_have_is_a_failure_with_its_reason(gh) -> None:
    answer, _ = gh
    answer(**{"check-runs": {"code": 1, "stderr": "gh: No commit found for SHA (HTTP 422)"}})

    with pytest.raises(GitHubError, match="No commit found"):
        GhCli().checks("o/a", HEAD)


def test_a_pull_request_is_opened_ready_when_it_is_to_be_merged(gh) -> None:
    answer, calls = gh
    answer(**{"repo view": {"stdout": "trunk"}, "pr create": {"stdout": URL}})

    assert GhCli().create_ready_pull_request("o/a", "cdeck/1-x", "T", "B") == URL

    create = calls()[-1]
    assert "--draft" not in create
    assert create[create.index("--base") + 1] == "trunk"


def test_a_draft_is_marked_ready(gh) -> None:
    _, calls = gh

    GhCli().mark_ready("o/a", URL)

    assert calls() == [["pr", "ready", URL, "--repo", "o/a"]]


@pytest.mark.parametrize("method", ["merge", "squash", "rebase"])
def test_a_pull_request_is_merged_by_the_method_with_the_expected_head(gh, method: str) -> None:
    _, calls = gh

    GhCli().merge_open_pull_request("o/a", URL, method, HEAD)

    [call] = calls()
    assert call[:3] == ["pr", "merge", URL]
    assert f"--{method}" in call
    assert call[call.index("--match-head-commit") + 1] == HEAD


def test_a_merge_never_asks_for_administrator_rights_auto_merge_or_a_deleted_branch(gh) -> None:
    _, calls = gh

    GhCli().merge_open_pull_request("o/a", URL, "merge", HEAD)

    [call] = calls()
    forbidden = {"--admin", "--auto", "--delete-branch", "-d"}
    assert not forbidden & set(call)


def test_githubs_refusal_of_a_merge_reaches_the_user_in_its_own_words(gh) -> None:
    answer, _ = gh
    answer(
        **{
            "pr merge": {
                "code": 1,
                "stderr": "X Pull request o/a#3 is not mergeable: 2 of 2 required checks pending.",
            }
        }
    )

    with pytest.raises(GitHubError, match="2 of 2 required checks pending"):
        GhCli().merge_open_pull_request("o/a", URL, "merge", HEAD)


def test_an_unknown_merge_method_is_refused_before_gh_is_asked(gh) -> None:
    with pytest.raises(GitHubError):
        GhCli().merge_open_pull_request("o/a", URL, "fast-forward", HEAD)


RUN_URL = "https://github.com/o/a/actions/runs/1/job/2"
ACTIONS = {"slug": "github-actions"}


def actions_run(name: str, run_id: int, conclusion: str = "failure", app: dict = ACTIONS) -> dict:
    return {
        **done(name, conclusion),
        "id": run_id,
        "app": app,
        "html_url": f"https://github.com/o/a/actions/runs/1/job/{run_id}",
    }


def job(*steps: tuple[str, str]) -> dict:
    return {"stdout": json.dumps({"steps": [{"name": n, "conclusion": c} for n, c in steps]})}


def test_a_failed_actions_run_names_its_failing_step_and_page(gh) -> None:
    answer, calls = gh
    answer(
        **checks_answers([actions_run("checks", 2)], []),
        **{"actions/jobs/2": job(("Set up", "success"), ("Backend lint and format", "failure"))},
    )

    found = GhCli().checks("o/a", HEAD)

    assert found == Checks("failed", (FailedCheck("checks", RUN_URL, "Backend lint and format"),))
    assert any("repos/o/a/actions/jobs/2" in call for call in calls())


def test_several_failed_checks_keep_their_order(gh) -> None:
    answer, _ = gh
    status = {"context": "ci", "state": "failure", "target_url": "https://ci.example/1"}
    answer(
        **checks_answers([actions_run("checks", 2), actions_run("build", 3)], [status]),
        **{
            "actions/jobs/2": job(("Lint", "failure")),
            "actions/jobs/3": job(("Compile", "cancelled")),
        },
    )

    found = GhCli().checks("o/a", HEAD)

    assert found.failed == (
        FailedCheck("checks", RUN_URL, "Lint"),
        FailedCheck("build", "https://github.com/o/a/actions/runs/1/job/3", "Compile"),
        FailedCheck("ci", "https://ci.example/1"),
    )


def test_a_failed_run_of_another_app_has_no_step_and_no_jobs_call(gh) -> None:
    answer, calls = gh
    other = actions_run("ext", 4, app={"slug": "other"})
    answer(**checks_answers([other], []))

    found = GhCli().checks("o/a", HEAD)

    assert found.failed == (FailedCheck("ext", "https://github.com/o/a/actions/runs/1/job/4"),)
    assert not any("actions/jobs" in " ".join(call) for call in calls())


def test_a_jobs_call_that_fails_leaves_the_check_without_a_step(gh) -> None:
    answer, _ = gh
    answer(
        **checks_answers([actions_run("checks", 2)], []),
        **{"actions/jobs/2": {"code": 1, "stderr": "HTTP 404"}},
    )

    assert GhCli().checks("o/a", HEAD) == Checks("failed", (FailedCheck("checks", RUN_URL),))


def test_a_run_with_no_failed_step_has_no_step(gh) -> None:
    answer, _ = gh
    answer(
        **checks_answers([actions_run("checks", 2)], []),
        **{"actions/jobs/2": job(("Set up", "success"))},
    )

    assert GhCli().checks("o/a", HEAD) == Checks("failed", (FailedCheck("checks", RUN_URL),))


def test_a_passing_commit_makes_no_jobs_call(gh) -> None:
    answer, calls = gh
    answer(**checks_answers([actions_run("checks", 2, "success")], []))

    assert GhCli().checks("o/a", HEAD) == Checks("passed")
    assert not any("actions/jobs" in " ".join(call) for call in calls())
