"""How the GitHub adapter reads the author of Issues, against a stand-in for `gh`."""

import pytest
from test_github_comments import Answer, gh  # noqa: F401  (the fixture)

from cdeck.github import GhCli

pytestmark = pytest.mark.heavy


def node(number: int, author: str | None) -> dict:
    return {
        "number": number,
        "title": "a title",
        "body": "",
        "url": f"https://github.com/octo/alpha/issues/{number}",
        "author": {"login": author} if author else None,
        "labels": {"totalCount": 0, "nodes": []},
    }


def test_the_author_of_open_and_closed_issues_is_read(gh: Answer) -> None:  # noqa: F811
    open_page = {
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [node(1, "octocat"), node(2, None)],
    }
    closed = {
        **node(3, "hubot"),
        "state": "CLOSED",
        "stateReason": "COMPLETED",
        "closedAt": "2026-03-01T00:00:00Z",
    }
    calls = gh(
        {"data": {"repository": {"hasIssuesEnabled": True, "issues": open_page}}},
        {"data": {"repository": {"hasIssuesEnabled": True, "i3": closed}}},
    )

    snapshot = GhCli().snapshot("octo/alpha", [3])

    assert [issue.author for issue in snapshot.open_issues] == ["octocat", None]
    assert [issue.author for issue in snapshot.closed] == ["hubot"]
    for call in calls():
        assert "author { login }" in " ".join(call)
