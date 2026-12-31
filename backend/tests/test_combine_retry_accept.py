# ruff: noqa: F811  (the `parent` fixture is imported, and the tests take it by name)
"""The two ways on from a Combine step that failed while an Agent could resolve its Conflicts
(ADR-0038): a Retry, with your note and raised limits, and Accept where only other branches or tags
changed, which has to rebuild what cdeck took off the branch.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, dispatched, finished, get_run, retry_run
from test_combine_asking import QUESTION, answered, asks, holds
from test_combine_resolutions import (  # noqa: F401  (`parent` is a fixture)
    CANNOT,
    GATE,
    RESOLVE,
    Parent,
    at_the_gate,
    parent,
    resolving,
    until,
)
from test_combine_steps import go, step_of
from test_delegate_steps import children_commit  # noqa: F401  (an autouse fixture)
from test_file_changing_steps import LOOK
from test_gate_steps import answer
from test_join_steps import settle
from test_post_step_checks import accept
from test_run_restarts import restarted
from workflow_helpers import write_workflow

from cdeck.workflows.branch_merging.resolving import commit_message


class Stopped(Exception):
    """cdeck stopped, as it would have if it went down."""


def combine_of(parent: Parent) -> dict:
    return step_of(parent.run, "combine")


def look(parent: Parent) -> Callable[[], object]:
    return parent.client.app.state.runs.look


def is_back(parent: Parent) -> bool:
    return (
        parent.head == parent.start
        and parent.git.unfinished_work(str(parent.path)) is None
        and parent.git.branch_of(parent.path) == parent.branch
    )


def stop_after(parent: Parent, method: str, act: Callable[[], object]) -> None:
    """Let `act` go on until cdeck stops as that call of git is through."""
    parent.git.crash_after[method] = Stopped()
    until(lambda: (act(), method not in parent.git.crash_after)[1])


# --- Retry ---------------------------------------------------------------------------------------


def test_a_retry_tells_each_attempt_the_note_of_your_no(client: TestClient, parent: Parent) -> None:
    parent.begin(*[resolving("a.txt"), resolving("b.txt")] * 2, CANNOT, resolving("a.txt"))
    parent.conflict(1, "a.txt")
    parent.conflict(2, "b.txt")
    first = parent.settled("at_gate")["gate"]["message"]
    note = "Keep {{ task }} as theirs has it."
    assert answer(client, parent.id, "no", note).status_code == 200

    assert retry_run(client, parent.id).status_code == 200
    again = settle(client, parent.id, "at_gate")

    without, with_note = parent.calls()[:2], parent.calls()[2:]
    assert all(note not in call["stdin"] for call in without)
    assert all(note in call["stdin"] for call in with_note) and len(with_note) == 2
    # The earlier Gate stays as it was, and a new one waits.
    assert again["gate"]["step_key"] == f"{GATE}:2"
    earlier = step_of(again, GATE)
    assert earlier["output"] == {"answer": "no", "note": note}
    assert (earlier["state"], "kept both sides of b.txt" in first) == ("succeeded", True)

    # It is the last Answer that counts: a `no` without a note has nothing to say.
    assert answer(client, parent.id, "no").status_code == 200
    assert retry_run(client, parent.id).status_code == 200
    settle(client, parent.id, "failed")
    refused = "# The user's note on the last try"
    last = parent.calls()[4]["stdin"]
    assert all(refused in call["stdin"] for call in with_note) and refused not in last
    # The earlier note is still among what you said during the Run (ADR-0076), and only there.
    before, said = last.split("# What the user said during this Run")
    assert note not in before and said.count(note) == 1
    assert before == without[0]["stdin"].split("# What the user said during this Run")[0]


def test_a_note_stays_for_the_retry_after_one_that_failed(
    client: TestClient, parent: Parent
) -> None:
    at_the_gate(parent, resolving("a.txt", outcome="cannot_resolve"), resolving("a.txt"))
    assert answer(client, parent.id, "no", "Keep theirs.").status_code == 200
    for state in ("failed", "at_gate"):
        assert retry_run(client, parent.id).status_code == 200
        settle(client, parent.id, state)

    assert ["Keep theirs." in call["stdin"] for call in parent.calls()] == [False, True, True]


def test_raised_limits_are_in_force_for_every_attempt_of_the_retry(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(
        resolving("a.txt", outcome="cannot_resolve"),
        *[resolving("a.txt"), resolving("b.txt")] * 2,
        resolve=RESOLVE.replace("{}", "{limits: {minutes: 7, usd: 2}}"),
    )
    parent.conflict(1, "a.txt")
    parent.conflict(2, "b.txt")
    parent.failed()

    refused = retry_run(client, parent.id, {"limits": {"tokens": 1000}})
    assert (refused.status_code, refused.json()["reason"]) == (422, "limit_not_taken")
    assert parent.run["state"] == "failed"
    assert retry_run(client, parent.id, {"limits": {"minutes": 20}}).status_code == 200
    settle(client, parent.id, "at_gate")
    raised = {"minutes": 20, "usd": 2, "turns": None}
    assert [a["limits"] for a in combine_of(parent)["attempts"][1:]] == [raised] * 2

    # As for an Agent step, what you leave as it is stays as the last Attempt had it.
    assert answer(client, parent.id, "no").status_code == 200
    assert retry_run(client, parent.id, {"limits": {"usd": 9}}).status_code == 200
    settle(client, parent.id, "at_gate")
    assert [a["limits"] for a in combine_of(parent)["attempts"][3:]] == [{**raised, "usd": 9}] * 2


@pytest.mark.parametrize("failed_by", ["no", "cannot_resolve"])
def test_a_retry_after_you_merged_by_hand_needs_no_attempt_and_no_gate(
    client: TestClient, parent: Parent, failed_by: str
) -> None:
    if failed_by == "no":
        at_the_gate(parent)
        assert answer(client, parent.id, "no", "I do it.").status_code == 200
    else:
        parent.begin(resolving("a.txt", outcome="cannot_resolve"))
        parent.conflict(1, "a.txt")
        parent.failed()
    for branch in parent.child_branches:
        parent.git.merge_branch_into(parent.tmp_path, parent.branch, branch)
    mine, steps = parent.head, len(parent.run["steps"])

    assert retry_run(client, parent.id).status_code == 200
    done = settle(client, parent.id, "completed")

    combine = step_of(done, "combine")
    assert (combine["state"], len(combine["attempts"])) == ("succeeded", 1)
    assert (combine["output"]["tip"], combine["output"]["resolved"]) == (mine, [])
    assert len(done["steps"]) == steps


def test_a_retry_of_a_run_cancelled_at_the_gate_keeps_the_opt_in_and_takes_raised_limits(
    client: TestClient, parent: Parent
) -> None:
    at_the_gate(parent, resolving("a.txt"))
    assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200
    until(lambda: (look(parent)(), is_back(parent))[1])

    assert retry_run(client, parent.id, {"limits": {"minutes": 20}}).status_code == 200
    again = settle(client, parent.id, "at_gate")

    assert again["gate"]["step_key"] == f"{GATE}:2"
    assert [a["limits"]["minutes"] for a in step_of(again, "combine")["attempts"]] == [30, 20]


# --- Accept --------------------------------------------------------------------------------------


def agent_lingers(parent: Parent, path: str) -> None:
    """Carry the step on until the Agent has written the file, and is not through yet."""
    parent.release()
    file = parent.path / path
    until(lambda: (look(parent)(), file.exists() and file.read_text() == "merged\n")[1])


def fail_on_refs(parent: Parent, last: str, tag: str = "v1") -> dict:
    """Have another ref change while the Agent that resolves this file is at work, and the step
    once it has failed for that.
    """
    agent_lingers(parent, last)
    parent.git.make_tag(parent.tmp_path, tag)
    (parent.tmp_path / f"on-{last}").touch()
    combine = step_of(settle(parent.client, parent.id, "failed"), "combine")
    assert combine["failure_reason"] == "refs_changed"
    assert [c["ref"] for c in combine["ref_changes"]] == [f"refs/tags/{tag}"]
    assert combine["can_accept"] is True
    assert is_back(parent)
    return combine


def lingering(parent: Parent, path: str, **more) -> dict:
    return resolving(path, linger_until=str(parent.tmp_path / f"on-{path}"), **more)


def joined(parent: Parent) -> list[str]:
    """What was merged onto the branch since the step began, oldest first."""
    found, commit = [], parent.head
    while commit != parent.start:
        found.append(parent.git._joined.get(commit, commit))
        commit = parent.git._parents[commit]
    return found[::-1]


def test_accept_rebuilds_the_merge_goes_on_to_the_next_and_ends_at_the_gate(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(
        lingering(parent, "a.txt", write={"a.txt": "merged\n", "new/b.txt": "new\n"}),
        resolving("c.txt"),
    )
    parent.conflict(1, "a.txt")
    parent.conflict(2, "c.txt")
    fail_on_refs(parent, "a.txt")
    parent.git.collect_garbage()

    accepted = accept(client, parent.id)

    assert accepted.status_code == 200, accepted.text
    at_gate = settle(client, parent.id, "at_gate")
    combine = step_of(at_gate, "combine")
    assert [(a["state"], a["reason"]) for a in combine["attempts"]] == [("succeeded", None)] * 2
    assert combine["accepted"] is True and combine["failure_message"] is None
    assert combine["can_accept"] is False
    assert [c["ref"] for c in combine["ref_changes"]] == ["refs/tags/v1"]  # still to look at
    assert parent.git.unfinished_work(str(parent.path)) is None
    expected = {"a.txt": b"merged\n", "c.txt": b"merged\n", "new/b.txt": b"new\n"}
    assert parent.git._files_of(parent.head) == expected
    assert {path: (parent.path / path).read_bytes() for path in expected} == expected
    assert joined(parent)[-2:] == parent.tips[1:]
    for commit, child, path in (
        (parent.head, 2, "c.txt"),
        (parent.git._parents[parent.head], 1, "a.txt"),
    ):
        assert parent.git.messages[commit] == commit_message(
            parent.branch, parent.child_branches[child], [path]
        )
    assert "refs/tags/v1" in parent.git.refs(str(parent.path))  # nothing was restored
    for path in ("a.txt", "c.txt"):
        assert f"kept both sides of {path}" in at_gate["gate"]["message"]
    go(client, at_gate)
    resolved = combine_of(parent)["output"]["resolved"]
    assert [(r["files"], r["other_files"]) for r in resolved] == [
        (["a.txt"], ["new/b.txt"]),
        (["c.txt"], []),
    ]
    assert parent.run["state"] == "completed"


def test_accept_of_a_superseded_combine_step_leaves_the_branch_alone(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    offered = fail_on_refs(parent, "a.txt")
    assert offered["accept_note"] is not None
    write_workflow(parent.workflows, "look", LOOK, projects=parent.project["name"])
    stand_in_claude.script(
        parent.claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    later = finished(client, dispatched(client, parent.task_id, "look")["id"])
    assert later["state"] == "completed"

    combine = step_of(get_run(client, parent.id), "combine")
    assert (combine["can_accept"], combine["accept_note"]) == (False, None)
    refused = accept(client, parent.id)

    assert (refused.status_code, refused.json()["reason"]) == (409, "accept_not_offered")
    assert "later Run" in refused.json()["message"]
    assert is_back(parent)


def test_accept_rebuilds_the_earlier_resolutions_with_every_kind_of_file(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(lingering(parent, "a.txt"), lingering(parent, "b.txt"))
    parent.conflict(1, "a.txt")
    parent.conflict(2, "b.txt")
    parent.git.hold_files(parent.start, {"gone.txt": b"x\n", "kept.txt": b"kept\n"})
    (parent.path / "gone.txt").write_text("x\n")
    (parent.path / "kept.txt").write_text("kept\n")
    agent_lingers(parent, "a.txt")
    (parent.path / "gone.txt").unlink()
    (parent.path / "logo.bin").write_bytes(bytes(range(256)))
    (parent.path / "new.txt").write_text("new\n")
    (parent.tmp_path / "on-a.txt").touch()
    until(lambda: (look(parent)(), bool(parent.git.messages))[1])
    [earlier] = parent.git.messages
    fail_on_refs(parent, "b.txt")
    parent.git.collect_garbage()
    assert earlier not in parent.git._files

    assert accept(client, parent.id).status_code == 200
    at_gate = settle(client, parent.id, "at_gate")

    assert parent.git._parents[parent.head] == earlier
    assert parent.git._files_of(parent.head) == {
        "a.txt": b"merged\n",
        "b.txt": b"merged\n",
        "kept.txt": b"kept\n",
        "logo.bin": bytes(range(256)),
        "new.txt": b"new\n",
    }
    assert not (parent.path / "gone.txt").exists()
    assert (parent.path / "logo.bin").read_bytes() == bytes(range(256))
    assert len(parent.calls()) == 2
    for path in ("a.txt", "b.txt"):
        assert f"kept both sides of {path}" in at_gate["gate"]["message"]

    # A `no` still takes all of it off again.
    assert answer(client, parent.id, "no").status_code == 200
    assert is_back(parent)
    assert combine_of(parent)["can_accept"] is False


def test_accept_may_be_needed_for_one_merge_after_the_other(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(
        resolving("z.txt", outcome="cannot_resolve"),
        lingering(parent, "a.txt"),
        lingering(parent, "b.txt"),
    )
    parent.conflict(1, "a.txt")
    parent.conflict(2, "b.txt")
    parent.settled("failed")
    assert retry_run(client, parent.id, {"limits": {"minutes": 20}}).status_code == 200
    fail_on_refs(parent, "a.txt", "v1")
    assert accept(client, parent.id).status_code == 200
    fail_on_refs(parent, "b.txt", "v2")
    assert accept(client, parent.id).status_code == 200

    go(client, settle(client, parent.id, "at_gate"))

    combine = combine_of(parent)
    assert [r["files"] for r in combine["output"]["resolved"]] == [["a.txt"], ["b.txt"]]
    # The limits of the Retry hold for the merges after the Accept too.
    assert [a["limits"]["minutes"] for a in combine["attempts"]] == [30, 20, 20]


@pytest.mark.parametrize("change", ["commit", "file", "branch"])
def test_accept_is_refused_where_the_branch_or_the_files_changed_since(
    client: TestClient, parent: Parent, change: str
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    if change == "commit":
        parent.git.commit(parent.path)
    elif change == "file":
        (parent.path / "mine.txt").write_text("mine")
    else:
        parent.git.switch_branch(parent.path, "elsewhere")
    head, before = parent.head, parent.run

    refused = accept(client, parent.id)

    assert (refused.status_code, refused.json()["reason"]) == (409, "changed_since")
    assert parent.branch in refused.json()["message"]
    look(parent)()
    assert (parent.head, parent.run) == (head, before)
    assert (parent.path / "mine.txt").exists() == (change == "file")

    if change == "file":  # once it is out of the way, nothing keeps you from it
        (parent.path / "mine.txt").unlink()
        assert accept(client, parent.id).status_code == 200
        settle(client, parent.id, "at_gate")


def test_accept_is_an_approval_of_the_text_as_it_is_now(client: TestClient, parent: Parent) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    shown = client.get(f"/api/runs/{parent.id}/text").json()
    client.patch(f"/api/tasks/{parent.task_id}", json={"title": "another"})

    assert accept(client, parent.id, approved=None).status_code >= 400
    assert accept(client, parent.id, approved=shown).status_code == 409
    assert parent.run["state"] == "failed" and is_back(parent)
    assert accept(client, parent.id).status_code == 200


def test_accept_is_not_offered_for_refs_along_with_another_problem(
    client: TestClient, parent: Parent
) -> None:
    carry_on = parent.tmp_path / "on-a.txt"
    parent.begin(resolving("a.txt", outcome="cannot_resolve", linger_until=str(carry_on)))
    parent.conflict(1, "a.txt")
    agent_lingers(parent, "a.txt")
    parent.git.make_tag(parent.tmp_path, "v1")
    carry_on.touch()

    combine = parent.failed()

    assert combine["failure_reason"] == "combine_conflict"
    assert "refs/tags/v1" in combine["failure_message"]
    assert combine["can_accept"] is False
    assert accept(client, parent.id).json()["reason"] == "accept_not_offered"


def test_accept_is_not_offered_where_git_could_not_keep_the_work(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    agent_lingers(parent, "a.txt")
    parent.git.keep_failure = "the disk is full"
    parent.git.make_tag(parent.tmp_path, "v1")
    (parent.tmp_path / "on-a.txt").touch()

    combine = parent.failed()

    assert (combine["failure_reason"], combine["can_accept"]) == ("refs_changed", False)
    assert accept(client, parent.id).json()["reason"] == "accept_not_offered"


def test_accept_is_not_offered_after_a_retry_or_for_a_branch_that_moved(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(lingering(parent, "a.txt"), resolving("a.txt", outcome="cannot_resolve"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")

    assert retry_run(client, parent.id).status_code == 200
    again = settle(client, parent.id, "failed")

    combine = step_of(again, "combine")
    assert (combine["failure_reason"], combine["can_accept"]) == ("combine_conflict", False)
    assert accept(client, parent.id).json()["reason"] == "accept_not_offered"


def test_an_accept_that_git_refuses_leaves_the_step_as_it_had_failed(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    [file] = parent.tmp_path.rglob("resolution.pack")
    kept = file.read_text()
    file.write_text(kept[:-5])
    assert accept(client, parent.id).status_code == 200

    combine = step_of(settle(client, parent.id, "failed"), "combine")

    assert (combine["failure_reason"], combine["can_accept"]) == ("refs_changed", True)
    assert "could not be put back onto" in combine["failure_message"]
    assert "refs/tags/v1" in combine["failure_message"]
    assert combine["attempts"][0]["state"] == "failed"
    assert is_back(parent)
    file.unlink()
    assert accept(client, parent.id).json()["reason"] == "resolution_gone"
    file.write_text(kept)
    assert accept(client, parent.id).status_code == 200
    settle(client, parent.id, "at_gate")


def test_what_you_change_before_an_accept_is_carried_out_is_not_lost(
    client: TestClient, parent: Parent, session_host: FakeSessionHost
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    session_host.open(parent.task_id)
    assert accept(client, parent.id).status_code == 200
    look(parent)()
    assert parent.run["queued_for"] == "session" and is_back(parent)
    (parent.path / "mine.txt").write_text("mine")
    session_host.end(parent.task_id)

    combine = step_of(settle(client, parent.id, "failed"), "combine")

    assert (parent.path / "mine.txt").read_text() == "mine"
    assert (combine["failure_reason"], combine["can_accept"]) == ("refs_changed", True)
    assert "uncommitted changes" in combine["failure_message"]


def test_accept_makes_a_worktree_that_is_gone_anew(client: TestClient, parent: Parent) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    parent.git.remove_worktree(str(parent.tmp_path), str(parent.path), discard=True)

    assert accept(client, parent.id).status_code == 200
    settle(client, parent.id, "at_gate")

    [path] = [p for p, (_, branch) in parent.git.worktrees.items() if branch == parent.branch]
    assert (path / "a.txt").read_text() == "merged\n"


@pytest.mark.parametrize("stopped_at", ["failed", "accepted", "restore_files"])
def test_accept_works_after_a_restart(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    git: FakeGit,
    push_sender: FakePushSender,
    stopped_at: str,
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    if stopped_at != "failed":
        assert accept(client, parent.id).status_code == 200
    if stopped_at == "restore_files":
        stop_after(parent, stopped_at, look(parent))
        assert git.unfinished_work(str(parent.path)) is not None
    git.collect_garbage()

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        if stopped_at == "failed":
            assert accept(again, parent.id).status_code == 200
        at_gate = settle(again, parent.id, "at_gate")
        assert "kept both sides of a.txt" in at_gate["gate"]["message"]
        assert joined(parent)[-2:] == parent.tips[1:]
        assert git.unfinished_work(str(parent.path)) is None
        assert len(parent.calls()) == 1
        assert get_run(again, parent.id)["state"] == "at_gate"


@pytest.mark.parametrize("stopped_in", ["restore_files", "restore_resolution"])
@pytest.mark.parametrize("then", ["go on", "cancel", "your commit"])
def test_a_stop_during_accept_leaves_no_half_made_merge(
    client: TestClient, parent: Parent, stopped_in: str, then: str
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    assert accept(client, parent.id).status_code == 200
    stop_after(parent, stopped_in, look(parent))

    if then == "cancel":
        assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200
        until(lambda: (look(parent)(), is_back(parent))[1])
        return
    if then == "your commit":
        parent.git.commit(parent.path)
        mine = parent.head
        combine = step_of(settle(client, parent.id, "failed"), "combine")
        assert parent.head == mine
        assert combine["failure_reason"] == "refs_changed"
        assert accept(client, parent.id).json()["reason"] == "changed_since"
        return
    settle(client, parent.id, "at_gate")
    assert parent.git.unfinished_work(str(parent.path)) is None
    assert joined(parent).count(parent.tips[1]) == 1


def test_a_resolution_a_stopped_accept_left_on_the_branch_still_gets_its_gate(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(lingering(parent, "a.txt"))
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    assert accept(client, parent.id).status_code == 200
    stop_after(parent, "restore_resolution", look(parent))
    parent.git.commit(parent.path)  # yours, on top of what Accept put there
    assert settle(client, parent.id, "failed")["state"] == "failed"
    assert parent.git._joined.get(parent.git._parents[parent.head]) == parent.tips[1]

    assert retry_run(client, parent.id).status_code == 200
    at_gate = settle(client, parent.id, "at_gate")

    assert at_gate["gate"]["step_key"] == GATE
    assert "kept both sides of a.txt" in at_gate["gate"]["message"]
    assert len(parent.calls()) == 1


@pytest.mark.parametrize("resolved_before", [False, True])
def test_accept_leaves_a_result_that_asked_with_the_run_asking_and_the_branch_before_that_merge(
    client: TestClient, parent: Parent, resolved_before: bool
) -> None:
    ask = asks(linger_until=str(parent.tmp_path / "on-a.txt"), write_files={"a.txt": "merged\n"})
    parent.begin(*([resolving("z.txt")] if resolved_before else []), ask, resolving("a.txt"))
    if resolved_before:
        parent.conflict(0, "z.txt")
    parent.conflict(1, "a.txt")
    fail_on_refs(parent, "a.txt")
    parent.git.collect_garbage()

    assert accept(client, parent.id).status_code == 200
    run = settle(client, parent.id, "asking")

    combine = step_of(run, "combine")
    assert (combine["state"], combine["accepted"], combine["can_accept"]) == (
        "waiting",
        True,
        False,
    )
    assert combine["attempts"][-1]["questions"] == QUESTION
    assert run["asking"]["questions"] == QUESTION
    assert parent.git.unfinished_work(str(parent.path)) is None
    assert (holds(parent, 0), holds(parent, 1)) == (True, False)
    if resolved_before:
        assert [parent.head] == list(parent.git.messages)
        assert (parent.path / "z.txt").read_text() == "merged\n"
    else:
        assert parent.head != parent.start  # only the clean merge of the first child

    answered(parent, "keep it")
    at_gate = settle(client, parent.id, "at_gate")
    assert "kept both sides of a.txt" in at_gate["gate"]["message"]
