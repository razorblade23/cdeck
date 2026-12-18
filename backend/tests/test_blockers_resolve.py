"""A Child Run whose blockers' branches clash has an Agent resolve the Conflict, in a step of its
own, `cdeck:blockers`, with no Gate (ADR-0049) when its Delegate step has `resolve:`; and fails
all or nothing, with the Worktree put back, when it can't.
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import get_run, retry_run
from test_combine_steps import step_of
from test_creating_task_steps import DELEGATING
from test_join_steps import settle
from test_several_blockers import BUILT, begin, branch_of, stored, worktree_of
from test_web_push import register
from workflow_helpers import write_workflow

RESOLVE = "    resolve: {}\n"


def resolving(
    *paths: str, write: dict[str, str] | None = None, outcome: str = "resolved", **more
) -> dict:
    """An Agent that writes these files (each of `paths`, unless told) and says why for `paths`.
    It may not ask, so it has no questions to give.
    """
    given = {
        "outcome": outcome,
        "files": [{"path": path, "reason": f"kept both sides of {path}"} for path in paths],
        "reason": "" if outcome == "resolved" else "the two sides contradict each other",
    }
    return {
        "write_files": {path: "merged\n" for path in paths} if write is None else write,
        "lines": [stand_in_claude.init(), stand_in_claude.result(given)],
        **more,
    }


class Clash:
    """Pieces 0, 1 and 2 are independent, and piece 3 builds on them. Merging each of the pieces
    named in `clashes` into piece 3 conflicts in those files. Piece 3 waits for a Session to end.
    """

    def __init__(self, client, git, session_host, tmp_path, workflows, claude) -> None:
        self.client, self.git, self.host = client, git, session_host
        self.tmp_path, self.workflows, self.claude = tmp_path, workflows, claude

    def begin(self, clashes: dict[int, list[str]], *agents: dict, resolve: str = RESOLVE) -> None:
        count = 1 + max(clashes)
        blockers: list = [None] * count + [list(range(count))]
        self.children = begin(
            self.client,
            self.git,
            self.tmp_path,
            self.workflows,
            self.claude,
            blockers,
            results=[BUILT] * count + [*agents, BUILT],
            join=True,  # so that the Parent is unfinished while a child is retried
            delegate_extra=resolve,
        )
        self.last = self.children[-1]
        self.done = [settle(self.client, c["id"], "completed") for c in self.children[:1]]
        self.host.open(self.last["task_id"])  # holds the last piece back until the clash is set
        for child in self.children[1:-1]:
            self.done.append(settle(self.client, child["id"], "completed"))
        for piece, files in clashes.items():
            self.git.conflicts[self.end_of(piece)] = files

    def end_of(self, piece: int) -> str:
        return stored(self.client, self.children[piece]).end_commit or ""

    def settled(self, state: str) -> dict:
        self.host.end(self.last["task_id"])
        return settle(self.client, self.last["id"], state)

    @property
    def path(self) -> str:
        return worktree_of(self.client, self.last)

    def calls(self) -> list[dict]:
        return stand_in_claude.calls(self.claude)


@pytest.fixture
def clash(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> Clash:
    return Clash(client, git, session_host, tmp_path, workflows, claude)


def blockers_step(run: dict) -> dict:
    return step_of(run, "cdeck:blockers")


def test_an_agent_resolves_the_conflict_and_the_child_goes_on_with_no_gate(
    client: TestClient, clash: Clash, push_sender: FakePushSender
) -> None:
    register(client)
    clash.begin({1: ["a.txt"]}, resolving("a.txt"))

    done = clash.settled("completed")

    step = blockers_step(done)
    assert (step["type"], step["state"]) == ("blockers", "succeeded")
    # It stands just before the first step that changes files.
    keys = [s["key"] for s in done["steps"]]
    assert keys.index("cdeck:blockers") + 1 == keys.index("build")
    [attempt] = step["attempts"]
    assert attempt["state"] == "succeeded"
    assert attempt["merge"] == {
        "child_branch": branch_of(client, clash.children[1]),
        "branch": branch_of(client, clash.last),
        "files": ["a.txt"],
    }
    [shown] = step["resolutions"]["resolutions"]
    assert [(f["path"], f["reason"]) for f in shown["files"]] == [
        ("a.txt", "kept both sides of a.txt")
    ]
    # No Gate, nothing to answer, nobody told.
    assert done["gate"] is None
    assert all(s["type"] != "gate" for s in done["steps"])
    assert client.get("/api/desk").json()["needs_you"] == []
    assert [m for _, m in push_sender.sent if str(clash.last["id"]) in str(m)] == []
    # The merge commit says an Agent resolved it, and the Run's work begins after it.
    [merge] = [commit for commit in clash.git.messages]
    assert "An Agent resolved" in clash.git.messages[merge]
    assert stored(client, done).base == merge


def test_the_agent_is_told_the_merge_and_the_texts_and_may_not_ask(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt"))

    clash.settled("completed")

    prompt = next(c for c in clash.calls() if "A merge met a conflict" in str(c))
    text = str(prompt)
    for told in (
        branch_of(client, clash.children[1]),
        branch_of(client, clash.last),
        "a.txt",
        "Piece 2",  # the Child Task's text
        "Piece 1",  # the blocker being merged
        "Piece 0",  # one already merged
        "cannot ask",
    ):
        assert told in text, told
    assert "asking" not in text


def test_an_agent_that_cannot_resolve_fails_the_child_with_its_reason_and_the_worktree_goes_back(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt", outcome="cannot_resolve"))

    failed = clash.settled("failed")

    step = blockers_step(failed)
    assert (step["state"], step["failure_reason"]) == ("failed", "blockers_conflict")
    assert "contradict each other" in step["failure_message"]
    assert clash.git.head_of(Path(clash.path)) == clash.end_of(0)
    assert stored(client, failed).base == clash.end_of(0)
    assert clash.git.unfinished_work(clash.path) is None
    assert clash.git.merging == set()


def test_an_agent_that_asks_anyway_fails_the_child_with_no_gate_and_the_worktree_goes_back(
    client: TestClient, clash: Clash
) -> None:
    asking = resolving("a.txt", outcome="asking", write={})
    clash.begin({1: ["a.txt"]}, asking)

    failed = clash.settled("failed")

    step = blockers_step(failed)
    # The Agent's answer has no way to ask, so it does not match the schema.
    assert (step["state"], step["failure_reason"]) == ("failed", "output_not_matching_schema")
    assert failed["gate"] is None
    assert all(s["type"] != "gate" for s in failed["steps"])
    assert clash.git.head_of(Path(clash.path)) == clash.end_of(0)
    assert clash.git.unfinished_work(clash.path) is None
    assert clash.git.merging == set()


def test_a_worktree_the_agent_leaves_with_markers_fails_the_child(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt", "b.txt"]}, resolving("a.txt", "b.txt", write={"a.txt": "merged\n"}))

    failed = clash.settled("failed")

    step = blockers_step(failed)
    assert step["failure_reason"] == "blockers_conflict"
    assert "markers in: b.txt" in step["failure_message"]
    assert clash.git.head_of(Path(clash.path)) == clash.end_of(0)
    assert clash.git.unfinished_work(clash.path) is None


def test_a_later_blocker_that_fails_puts_the_whole_set_back(
    client: TestClient, clash: Clash
) -> None:
    clash.begin(
        {1: ["a.txt"], 2: ["b.txt"]},
        resolving("a.txt"),
        resolving("b.txt", outcome="cannot_resolve"),
    )

    failed = clash.settled("failed")

    step = blockers_step(failed)
    assert [a["state"] for a in step["attempts"]] == ["succeeded", "failed"]
    assert step["failure_reason"] == "blockers_conflict"
    assert "contradict each other" in step["failure_message"]
    # The merge of the first, which was resolved, is gone too.
    assert clash.git.head_of(Path(clash.path)) == clash.end_of(0)
    assert stored(client, failed).base == clash.end_of(0)
    assert clash.git.merging == set()


@pytest.mark.parametrize("path", [".mcp.json", "x/.claude/settings.json", ".agents/skills/a.md"])
def test_a_conflict_in_a_protected_file_starts_no_agent(
    client: TestClient, clash: Clash, path: str
) -> None:
    clash.begin({1: ["a.txt", path]}, resolving("a.txt"))
    before = len(clash.calls())

    failed = clash.settled("failed")

    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "blockers_conflict"
    assert path in step["failure_message"]
    assert "Session" in step["failure_message"]
    assert "cdeck:blockers" not in [s["key"] for s in failed["steps"]]
    assert len(clash.calls()) == before  # the Agent that resolves was never called
    assert clash.git.head_of(Path(clash.path)) == clash.end_of(0)


def test_a_branch_that_cannot_be_put_back_is_named_by_the_commit_it_began_at(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt", outcome="cannot_resolve"))
    clash.git.put_back_fails = True

    failed = clash.settled("failed")

    step = blockers_step(failed)
    assert step["failure_reason"] == "branch_not_restored"
    assert clash.end_of(0) in step["failure_message"]


def test_a_workflow_file_edited_after_the_child_began_changes_nothing(
    client: TestClient, clash: Clash, workflows: Path
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt"))
    write_workflow(workflows, "flow", DELEGATING.format(extra=""))  # without `resolve:`

    done = clash.settled("completed")

    assert blockers_step(done)["state"] == "succeeded"


def test_a_retry_after_the_agent_gave_up_goes_on_when_the_files_no_longer_clash(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt", outcome="cannot_resolve"))
    failed = clash.settled("failed")
    clash.git.conflicts.clear()

    retried = retry_run(client, failed["id"])
    assert retried.status_code == 200, retried.text

    done = settle(client, failed["id"], "completed")
    # The step of the try that failed stays as it ended, and no Agent was needed for the next.
    assert blockers_step(done)["state"] == "failed"
    assert [s["key"] for s in done["steps"]].count("cdeck:blockers") == 1
    assert get_run(client, done["id"])["state"] == "completed"
