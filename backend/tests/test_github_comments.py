"""How the GitHub adapter reads Comments, against a stand-in for the `gh` CLI."""

import json
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cdeck.github import Comment, Comments, GhCli, GitHubError

pytestmark = pytest.mark.heavy

# Answers the nth call with the nth answer, after its `delay` in seconds if it has one, and records
# each call's arguments.
STAND_IN = f"""#!{sys.executable}
import json, sys, time
from pathlib import Path

here = Path(__file__).parent
log = here / "calls.jsonl"
calls = len(log.read_text().splitlines()) if log.exists() else 0
with log.open("a") as file:
    file.write(json.dumps(sys.argv[1:]) + "\\n")
answer = json.loads((here / "answers.json").read_text())[calls]
time.sleep(answer.pop("delay", 0))
print(json.dumps(answer))
sys.exit(1 if answer.get("errors") else 0)
"""

Answer = Callable[..., Callable[[], list[list[str]]]]


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Answer:
    """Give `gh` its answers, in order. Returns a way to see the calls made of it."""
    stand_in = tmp_path / "gh"
    stand_in.write_text(STAND_IN)
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))

    def answer(*answers: dict) -> Callable[[], list[list[str]]]:
        (tmp_path / "answers.json").write_text(json.dumps(answers))
        log = tmp_path / "calls.jsonl"
        return lambda: [json.loads(line) for line in log.read_text().splitlines()]

    return answer


def node(body: str, hour: int = 0, author: str | None = "octocat", hidden: bool = False) -> dict:
    return {
        "author": {"login": author} if author else None,
        "createdAt": f"2026-03-01T{hour:02}:00:00Z",
        "body": body,
        "isMinimized": hidden,
    }


def page(nodes: list, total: int | None = None, next_cursor: str | None = None) -> dict:
    comments = {
        "totalCount": len(nodes) if total is None else total,
        "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor},
        "nodes": nodes,
    }
    repository = {"hasIssuesEnabled": True, "issue": {"comments": comments}}
    return {"data": {"repository": repository}}


def read() -> Comments:
    return GhCli().comments("octo/alpha", 7)


def test_every_page_is_read_and_hidden_comments_are_only_counted(gh: Answer) -> None:
    calls = gh(
        page([node("one", 1), node("spam", 2, hidden=True)], total=4, next_cursor="c1"),
        page([node("two", 3, author=None), node("old", 4, hidden=True)], total=4),
    )

    result = read()

    assert result == Comments(
        visible=(
            Comment("octocat", datetime(2026, 3, 1, 1, tzinfo=UTC), "one"),
            Comment(None, datetime(2026, 3, 1, 3, tzinfo=UTC), "two"),
        ),
        hidden_count=2,
    )
    first, second = calls()
    assert not any(arg.startswith("cursor=") for arg in first)
    assert "cursor=c1" in second
    assert "owner=octo" in second and "name=alpha" in second
    assert any("issue(number: 7)" in arg for arg in second)
    assert not any("mutation" in arg for arg in first + second)


def test_a_comments_edit_time_is_read_and_is_none_for_one_never_edited(gh: Answer) -> None:
    edited = node("edited", 1) | {"lastEditedAt": "2026-03-01T05:00:00Z"}
    gh(page([edited, node("plain", 2) | {"lastEditedAt": None}, node("old", 3)]))

    found = read().visible

    assert [c.edited_at for c in found] == [datetime(2026, 3, 1, 5, tzinfo=UTC), None, None]


def test_the_query_asks_for_the_edit_time(gh: Answer) -> None:
    calls = gh(page([node("one", 1)]))

    read()

    assert any("lastEditedAt" in arg for arg in calls()[0])


def test_comments_come_oldest_first(gh: Answer) -> None:
    gh(page([node("newer", 5), node("older", 1)]))

    assert [c.body for c in read().visible] == ["older", "newer"]


def test_an_issue_without_comments(gh: Answer) -> None:
    gh(page([]))

    assert read() == Comments((), 0)


@pytest.mark.parametrize(
    ("answers", "message"),
    [
        ([page([node("one")], total=2)], "did not send all the Comments"),
        ([page([node("one")], total=2, next_cursor="")], "next page of Comments"),
        (
            [
                page([node("one")], total=3, next_cursor="c1"),
                page([node("two")], total=3, next_cursor="c1"),
            ],
            "next page of Comments",
        ),
        (
            [
                page([node("one")], total=2, next_cursor="c1"),
                {"errors": [{"message": "rate limited"}], "data": None},
            ],
            "rate limited",
        ),
        ([page([None])], "does not understand"),
        (
            [
                {
                    **page([node("one")]),
                    "errors": [{"message": "no access", "path": ["repository", "issue", "x"]}],
                }
            ],
            "no access",
        ),
        (
            [
                {
                    "data": {"repository": {"hasIssuesEnabled": True, "issue": None}},
                    "errors": [
                        {
                            "type": "NOT_FOUND",
                            "path": ["repository", "issue"],
                            "message": "Could not resolve to an Issue",
                        }
                    ],
                }
            ],
            "#7 is not an Issue in octo/alpha",
        ),
    ],
)
def test_an_incomplete_read_is_an_error(gh: Answer, answers: list[dict], message: str) -> None:
    gh(*answers)

    with pytest.raises(GitHubError, match=message):
        read()


@pytest.mark.parametrize(
    "answers",
    [
        [{**page([node("one")]), "delay": 30}],
        # Each page is in time by itself, but not the two together.
        [
            {**page([node("one")], total=2, next_cursor="c1"), "delay": 0.6},
            {**page([node("two")], total=2), "delay": 0.6},
        ],
    ],
    ids=["one slow page", "all the pages together"],
)
def test_a_time_limit_bounds_the_whole_read(gh: Answer, answers: list[dict]) -> None:
    gh(*answers)
    began = time.monotonic()

    with pytest.raises(GitHubError, match=r"did not answer within 1 s\."):
        GhCli().comments("octo/alpha", 7, time_limit=1)

    assert time.monotonic() - began < 5


def test_no_page_is_asked_for_once_the_time_is_up(gh: Answer, tmp_path: Path) -> None:
    gh(page([node("one")]))

    with pytest.raises(GitHubError, match="did not answer within 0 s"):
        GhCli().comments("octo/alpha", 7, time_limit=0)

    assert not (tmp_path / "calls.jsonl").exists()


def test_a_read_within_its_time_limit_is_complete(gh: Answer) -> None:
    gh(page([node("one")], total=2, next_cursor="c1"), page([node("two")], total=2))

    result = GhCli().comments("octo/alpha", 7, time_limit=20)

    assert [c.body for c in result.visible] == ["one", "two"]
