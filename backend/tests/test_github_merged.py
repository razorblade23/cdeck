"""How the GitHub adapter reads merged Pull requests by branch, against a stand-in for `gh`."""

from datetime import UTC, datetime

import pytest
from test_github_comments import Answer, gh  # noqa: F401  (the fixture)

from cdeck.github import GhCli, GitHubError, MergedPullRequest


def answer_of(**by_alias: dict) -> dict:
    return {"data": {"repository": {"hasIssuesEnabled": True, **by_alias}}}


def pulls(*nodes: dict) -> dict:
    return {"nodes": list(nodes)}


NODE = {
    "url": "https://github.com/octo/alpha/pull/3",
    "createdAt": "2026-01-02T03:04:05Z",
    "mergedAt": "2026-01-03T03:04:05Z",
    "headRepository": {"nameWithOwner": "octo/alpha"},
}


def test_the_merged_pull_requests_of_all_branches_are_one_call(gh: Answer) -> None:  # noqa: F811
    calls = gh(answer_of(b0=pulls(NODE), b1=pulls()))

    found = GhCli().merged_pull_requests("octo/alpha", ["cdeck/2-b", "cdeck/1-a"])

    assert found == {
        "cdeck/1-a": (
            MergedPullRequest(
                "https://github.com/octo/alpha/pull/3",
                datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
                datetime(2026, 1, 3, 3, 4, 5, tzinfo=UTC),
                "octo/alpha",
            ),
        )
    }
    [call] = calls()
    query = next(part for part in call if "pullRequests" in part)
    assert 'headRefName: "cdeck/1-a"' in query and "states: MERGED" in query


def test_a_branch_with_a_quote_is_sent_as_a_string_literal(gh: Answer) -> None:  # noqa: F811
    calls = gh(answer_of(b0=pulls()))

    GhCli().merged_pull_requests("octo/alpha", ['we"ird'])

    assert 'headRefName: "we\\"ird"' in next(p for p in calls()[0] if "pullRequests" in p)


def test_the_commit_the_branch_was_merged_at_is_read_when_given(gh: Answer) -> None:  # noqa: F811
    gh(answer_of(b0=pulls({**NODE, "headRefOid": "abc123"}), b1=pulls(NODE)))

    found = GhCli().merged_pull_requests("octo/alpha", ["a", "b"])

    assert found["a"][0].head_commit == "abc123"
    assert found["b"][0].head_commit is None


def test_a_deleted_fork_has_no_head_repo(gh: Answer) -> None:  # noqa: F811
    gh(answer_of(b0=pulls({**NODE, "headRepository": None})))

    [[pull]] = GhCli().merged_pull_requests("octo/alpha", ["x"]).values()

    assert pull.head_repo is None


def test_an_answer_that_is_not_understood_is_an_error(gh: Answer) -> None:  # noqa: F811
    gh(answer_of(b0=pulls({"url": "x"})))

    with pytest.raises(GitHubError):
        GhCli().merged_pull_requests("octo/alpha", ["x"])


def test_the_merge_commit_is_read_when_given(gh: Answer) -> None:  # noqa: F811
    calls = gh(
        answer_of(
            b0=pulls({**NODE, "mergeCommit": {"oid": "def456"}}),
            b1=pulls({**NODE, "mergeCommit": None}),
        )
    )

    found = GhCli().merged_pull_requests("octo/alpha", ["a", "b"])

    assert found["a"][0].merge_commit == "def456"
    assert found["b"][0].merge_commit is None
    assert "mergeCommit { oid }" in next(p for p in calls()[0] if "pullRequests" in p)
