"""How the GitHub adapter reads one Issue by its number, against a stand-in for `gh`."""

from datetime import UTC, datetime

import pytest
from test_github_comments import Answer, gh  # noqa: F401  (the fixture)

from cdeck.github import ClosedIssue, GhCli, GitHubError, Issue

pytestmark = pytest.mark.heavy


def node(state: str = "OPEN", reason: str | None = None, closed_at: str | None = None) -> dict:
    return {
        "number": 7,
        "title": "a title",
        "body": "a body",
        "url": "https://github.com/octo/alpha/issues/7",
        "author": {"login": "octocat"},
        "labels": {"totalCount": 2, "nodes": [{"name": "bug"}, {"name": "ready"}]},
        "state": state,
        "stateReason": reason,
        "closedAt": closed_at,
    }


def answer(issue: dict | None, *errors: dict, issues_enabled: bool = True) -> dict:
    repository = {"hasIssuesEnabled": issues_enabled, "issue": issue}
    found: dict = {"data": {"repository": repository}}
    return {**found, "errors": list(errors)} if errors else found


def not_found(number: int) -> dict:
    """What GitHub says of a number that names no Issue, a Pull request's among them."""
    return {
        "type": "NOT_FOUND",
        "path": ["repository", "issue"],
        "message": f"Could not resolve to an Issue with the number of {number}.",
    }


def read() -> Issue | None:
    return GhCli().issue("octo/alpha", 7)


FIELDS = (7, "a title", "a body", ("bug", "ready"), "https://github.com/octo/alpha/issues/7")


def test_one_open_issue_is_read_by_its_number_in_one_call(gh: Answer) -> None:  # noqa: F811
    calls = gh(answer(node()))

    found = read()

    assert found == Issue(*FIELDS, author="octocat")
    assert not isinstance(found, ClosedIssue)
    [call] = calls()
    assert "owner=octo" in call and "name=alpha" in call
    query = " ".join(call)
    assert "issue(number: 7)" in query
    assert "issues(" not in query  # never the list of Issues
    assert "mutation" not in query


def test_a_closed_issue_is_told_apart(gh: Answer) -> None:  # noqa: F811
    gh(answer(node("CLOSED", "NOT_PLANNED", "2026-03-01T00:00:00Z")))

    assert read() == ClosedIssue(
        *FIELDS,
        author="octocat",
        reason="not_planned",
        closed_at=datetime(2026, 3, 1, tzinfo=UTC),
    )


# GitHub answers an Issue that doesn't exist and a Pull request's number alike.
def test_a_missing_issue_or_a_pull_requests_number_is_none(gh: Answer) -> None:  # noqa: F811
    gh(answer(None, not_found(7)))

    assert read() is None


@pytest.mark.parametrize(
    ("given", "message"),
    [
        (
            {
                "data": {"repository": None},
                "errors": [
                    {
                        "type": "NOT_FOUND",
                        "path": ["repository"],
                        "message": "Could not resolve to a Repository with the name 'octo/alpha'.",
                    }
                ],
            },
            "Could not resolve to a Repository",
        ),
        (answer(None, not_found(7), issues_enabled=False), "Issues are disabled"),
        (answer(None, {"type": "RATE_LIMITED", "message": "API rate limit"}), "rate limit"),
        # Null without GitHub saying that there is no such Issue is not an answer.
        (answer(None), "gh failed"),
        (answer(node("MERGED")), "does not understand"),
        (answer({"number": 7}), "does not understand"),
    ],
)
def test_a_github_that_cannot_be_read_is_an_error(
    gh: Answer,  # noqa: F811
    given: dict,
    message: str,
) -> None:
    gh(given)

    with pytest.raises(GitHubError, match=message):
        read()
