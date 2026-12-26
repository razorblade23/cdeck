"""What the Gate after a Combine step shows of the Conflicts an Agent resolved, and when its `go`
is refused (ADR-0038).
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import retry_run
from test_combine_resolutions import (
    GATE,
    Parent,
    at_the_gate,
    parent,  # noqa: F401  (a fixture)
    resolving,
)
from test_combine_steps import go, step_of
from test_delegate_steps import (
    children_commit,  # noqa: F401  (an autouse fixture)
)
from test_gate_steps import answer
from test_join_steps import settle
from test_start import started

from cdeck.workflows.branch_merging.resolving import MAX_DIFFERENCE_CHARACTERS
from cdeck.workflows.runs import Runs


def shown(run: dict, gate: str = GATE) -> dict:
    """What the Gate shows, which no other Step does."""
    assert all(s["resolutions"] is None for s in run["steps"] if not s["key"].startswith(GATE))
    return step_of(run, gate)["resolutions"]


def side(parent: Parent, branch: str, *children: int) -> dict:  # noqa: F811
    return {
        "branch": branch,
        "children": [
            {
                "task_id": parent.children[n]["task_id"],
                "task_number": parent.children[n]["task_number"],
                "run_id": parent.children[n]["id"],
                "issue_number": None,
                "title": parent.children[n]["task_title"],
            }
            for n in children
        ],
    }


def difference(path: str, change: str, text: str = "", **more) -> dict:
    return {
        "path": path,
        "change": change,
        "binary": False,
        "text": text,
        "lines_left_out": 0,
        **more,
    }


def both_conflicts(parent: Parent) -> None:  # noqa: F811
    """Have the Run At the Gate after an Agent resolved one Conflict, then another."""
    parent.begin(
        resolving("a.txt", "b.txt", write={"a.txt": "ours\n", "b.txt": "both\n", "c.txt": "c\n"}),
        resolving("a.txt", write={"a.txt": "all\n"}),
    )
    parent.git.hold_files(parent.tips[1], {"a.txt": b"its work\n", "b.txt": b"\0"})
    parent.git.hold_files(parent.tips[2], {"a.txt": b"all\n"})
    parent.conflict(1, "a.txt", "b.txt")
    parent.conflict(2, "a.txt")
    parent.settled("at_gate")


def test_the_gate_shows_each_conflict_with_both_sides_and_their_differences(
    parent: Parent,  # noqa: F811
) -> None:
    both_conflicts(parent)

    found = shown(parent.run)

    assert (found["left_at"], found["tip"], found["moved"]) == (parent.head, parent.head, False)
    first, second = found["resolutions"]
    assert second["merge_commit"] == parent.head
    assert first["merge_commit"] == parent.git._parents[parent.head]
    assert first["onto"] == side(parent, parent.branch, 0)
    assert first["merged"] == side(parent, parent.child_branches[1], 1)
    assert first["files"] == [
        {
            "path": "a.txt",
            "reason": "kept both sides of a.txt",
            "against_onto": difference("a.txt", "added", "@@ -0,0 +1 @@\n+ours"),
            # The child's line is gone, which this side shows.
            "against_merged": difference("a.txt", "changed", "@@ -1 +1 @@\n-its work\n+ours"),
        },
        {
            "path": "b.txt",
            "reason": "kept both sides of b.txt",
            "against_onto": difference("b.txt", "added", "@@ -0,0 +1 @@\n+both"),
            "against_merged": difference("b.txt", "changed", binary=True),
        },
    ]
    assert first["other_files"] == [difference("c.txt", "added", "@@ -0,0 +1 @@\n+c")]
    assert second["onto"] == side(parent, parent.branch, 0, 1)
    assert second["merged"] == side(parent, parent.child_branches[2], 2)
    [file] = second["files"]
    assert file["against_onto"]["text"] == "@@ -1 +1 @@\n-ours\n+all"
    assert file["against_merged"] == difference("a.txt", "same")
    assert second["other_files"] == []


@pytest.mark.parametrize("given", ["go", "no", "cancel"])
def test_the_gate_goes_on_showing_it_once_answered_though_git_has_dropped_the_commits(
    client: TestClient,
    parent: Parent,  # noqa: F811
    given: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    both_conflicts(parent)
    before = shown(parent.run)

    if given == "cancel":
        assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200
    else:
        assert answer(client, parent.id, given).status_code == 200
        parent.settled("completed" if given == "go" else "failed")

    parent.git.difference_failure = "the commits are gone"
    monkeypatch.setattr(parent.git, "refs", lambda directory: {})
    assert shown(parent.run) == before


def test_a_restart_at_the_gate_changes_nothing_of_it(
    client: TestClient,
    parent: Parent,  # noqa: F811
) -> None:
    both_conflicts(parent)
    before, runs = shown(parent.run), client.app.state.runs
    client.app.state.runs = again = Runs(
        client.app.state.engine,
        runs._adapters["claude-code"],
        parent.git,
        lambda: None,
        read_paths=runs._read_paths,
    )
    again.look()

    assert shown(parent.run) == before
    assert parent.run["state"] == "at_gate"
    assert answer(client, parent.id, "go").status_code == 200
    assert shown(parent.run) == before


def test_a_retry_leaves_the_earlier_gate_readable(
    client: TestClient,
    parent: Parent,  # noqa: F811
) -> None:
    at_the_gate(parent, resolving("a.txt", write={"a.txt": "better\n"}))
    earlier = shown(parent.run)
    answer(client, parent.id, "no")
    assert retry_run(client, parent.id).status_code == 200

    again = settle(client, parent.id, "at_gate")

    assert shown(again) == earlier
    [latest] = shown(again, f"{GATE}:2")["resolutions"]
    assert latest["files"][0]["against_onto"]["text"].endswith("+better")


def test_a_very_long_difference_is_cut_with_the_lines_left_out_counted(
    parent: Parent,  # noqa: F811
) -> None:
    long = "".join(f"line {n}\n" for n in range(5000))
    parent.begin(resolving("a.txt", "b.txt", write={"a.txt": long, "b.txt": "x" * 30_000}))
    parent.conflict(1, "a.txt", "b.txt")

    many_lines, one_line = [
        file["against_onto"] for file in shown(parent.settled("at_gate"))["resolutions"][0]["files"]
    ]

    kept = many_lines["text"].split("\n")
    assert len(many_lines["text"]) <= MAX_DIFFERENCE_CHARACTERS
    assert kept[-1] == f"+line {len(kept) - 2}"  # whole, the first line being the hunk's
    assert len(kept) + many_lines["lines_left_out"] == 5001
    assert one_line["text"].endswith("x" * 100)
    assert len(one_line["text"]) == MAX_DIFFERENCE_CHARACTERS
    assert one_line["lines_left_out"] == 1


def test_the_gate_says_when_the_branch_has_moved_or_cannot_be_read(
    client: TestClient,
    parent: Parent,  # noqa: F811
) -> None:
    at_the_gate(parent)
    left_at = parent.head
    parent.git.commit(parent.path)

    found = shown(parent.run)
    assert (found["left_at"], found["tip"], found["moved"]) == (left_at, parent.head, True)

    del parent.git.branches[parent.git.worktrees[parent.path.resolve()]]
    found = shown(parent.run)
    assert (found["tip"], found["moved"]) == (None, True)

    parent.git.remove_repository(parent.tmp_path)
    found = shown(parent.run)
    assert (found["tip"], found["moved"]) == (None, None)


def refused(client: TestClient, parent: Parent, reason: str, status: int = 409) -> str:  # noqa: F811
    """Why `go` was refused, which must have changed nothing."""
    before, branches = parent.run, parent.git.branches_of(parent.tmp_path)

    response = answer(client, parent.id, "go", "a note")

    assert (response.status_code, response.json()["reason"]) == (status, reason), response.text
    client.app.state.runs.look()
    assert parent.run == before
    assert (before["state"], step_of(before, GATE)["output"]) == ("at_gate", None)
    assert parent.git.branches_of(parent.tmp_path) == branches
    return response.json()["message"]


def test_go_is_refused_while_a_session_is_open_and_keeps_what_it_committed(
    client: TestClient,
    session_host: FakeSessionHost,
    parent: Parent,  # noqa: F811
) -> None:
    at_the_gate(parent)
    started(client, parent.task_id)
    parent.git.commit(parent.path)

    assert "Session is open" in refused(client, parent, "session_open")

    session_host.end(parent.task_id)
    correction = parent.head
    go(client, parent.run)
    done = parent.settled("completed")
    assert step_of(done, "combine")["output"]["tip"] == correction == parent.head
    assert (shown(done)["tip"], shown(done)["moved"]) == (correction, True)


def test_go_is_refused_while_the_sessions_cannot_be_read(
    client: TestClient,
    session_host: FakeSessionHost,
    parent: Parent,  # noqa: F811
) -> None:
    at_the_gate(parent)
    session_host.listing_failure = "tmux is stuck"

    assert "tmux is stuck" in refused(client, parent, "sessions_unreadable", 502)


@pytest.mark.parametrize("path", ["a.txt", "mine.txt"], ids=["uncommitted", "untracked"])
def test_go_is_refused_with_work_left_in_the_worktree(
    client: TestClient,
    parent: Parent,  # noqa: F811
    path: str,
) -> None:
    at_the_gate(parent)
    (parent.path / path).write_text("mine")

    said = refused(client, parent, "worktree_dirty")

    assert "uncommitted changes or untracked files" in said and parent.branch in said
    assert (parent.path / path).read_text() == "mine"


def test_go_is_refused_when_a_childs_commit_is_gone_from_the_branch(
    client: TestClient,
    parent: Parent,  # noqa: F811
) -> None:
    at_the_gate(parent)
    key = parent.git.worktrees[parent.path.resolve()]
    parent.git.hold_files(parent.start, parent.git._files_of(parent.head))  # nothing uncommitted
    parent.git.branches[key] = parent.start

    said = refused(client, parent, "child_commit_missing")

    assert said.startswith(f"{parent.branch} no longer holds the commit of every combined")
    for child, tip in zip(parent.children, parent.tips, strict=True):
        assert f"T-{child['task_id']} {child['task_title']} ({tip[:8]})" in said

    del parent.git.branches[key]
    parent.git.remove_worktree(str(parent.tmp_path), str(parent.path), discard=True)
    assert parent.branch in refused(client, parent, "branch_gone")


def test_go_judges_the_branch_alone_once_the_worktree_is_gone(
    client: TestClient,
    git: FakeGit,
    parent: Parent,  # noqa: F811
) -> None:
    at_the_gate(parent)
    tip = parent.head
    (parent.path / "a.txt").write_text("not committed")
    git.remove_worktree(str(parent.tmp_path), str(parent.path), discard=True)
    assert not Path(parent.path).exists()

    go(client, parent.run)

    assert step_of(parent.settled("completed"), "combine")["output"]["tip"] == tip


@pytest.mark.parametrize("held_by", ["session", "unreadable", "file", "missing"])
def test_no_is_not_refused_for_what_refuses_go(
    client: TestClient,
    session_host: FakeSessionHost,
    parent: Parent,  # noqa: F811
    held_by: str,
) -> None:
    at_the_gate(parent)
    if held_by == "session":
        started(client, parent.task_id)
    elif held_by == "unreadable":
        session_host.listing_failure = "tmux is stuck"
    elif held_by == "file":
        (parent.path / "mine.txt").write_text("mine")
    else:
        parent.git.branches[parent.git.worktrees[parent.path.resolve()]] = parent.start

    assert answer(client, parent.id, "no").status_code == 200
    assert parent.run["state"] == "failed"
