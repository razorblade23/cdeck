"""How the GitHub adapter reads the parent and blockers of Issues, against a stand-in for `gh`."""

import pytest
from test_github_comments import Answer, gh  # noqa: F401  (the fixture)

from cdeck.github import GhCli, GitHubError, IssueLinks

pytestmark = pytest.mark.heavy


def answer_of(issues: dict[str, dict | None]) -> dict:
    return {"data": {"repository": {"hasIssuesEnabled": True, **issues}}}


def issue(parent: int | None, blockers: list[int], total: int | None = None) -> dict:
    return {
        "parent": {"number": parent} if parent else None,
        "blockedBy": {
            "totalCount": len(blockers) if total is None else total,
            "nodes": [{"number": n} for n in blockers],
        },
    }


def test_the_parent_and_blockers_of_each_issue_are_read(gh: Answer) -> None:  # noqa: F811
    calls = gh(answer_of({"i1": issue(None, []), "i2": issue(1, [3, 4])}))

    found = GhCli().issue_links("octo/alpha", [2, 1])

    assert found == {1: IssueLinks(None, ()), 2: IssueLinks(1, (3, 4))}
    assert len(calls()) == 1


def test_a_hundred_issues_are_one_request_and_a_hundred_and_one_are_two(gh: Answer) -> None:  # noqa: F811
    first = {f"i{n}": issue(None, []) for n in range(1, 101)}
    calls = gh(answer_of(first), answer_of({"i101": issue(None, [])}))

    found = GhCli().issue_links("octo/alpha", range(1, 102))

    assert sorted(found) == list(range(1, 102))
    assert len(calls()) == 2


def test_a_number_that_is_no_issue_is_left_out(gh: Answer) -> None:  # noqa: F811
    error = {"type": "NOT_FOUND", "path": ["repository", "i2"], "message": "no Issue"}
    gh({**answer_of({"i1": issue(None, []), "i2": None}), "errors": [error]})

    assert list(GhCli().issue_links("octo/alpha", [1, 2])) == [1]


def test_blockers_beyond_those_read_are_an_error(gh: Answer) -> None:  # noqa: F811
    gh(answer_of({"i1": issue(None, [2], total=60)}))

    with pytest.raises(GitHubError, match="too many blockers"):
        GhCli().issue_links("octo/alpha", [1])


def test_an_answer_that_is_not_understood_is_an_error(gh: Answer) -> None:  # noqa: F811
    gh(answer_of({"i1": {"parent": "x"}}))

    with pytest.raises(GitHubError):
        GhCli().issue_links("octo/alpha", [1])
