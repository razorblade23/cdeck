# ruff: noqa: F811  (the `clash` fixture is imported, and the tests take it by name)
"""What becomes of a Child Run that failed at `cdeck:blockers`, and what you may change while the
step waits (ADR-0049): a Retry merges the blockers anew, in a step of its own only if a merge still
conflicts, Accept puts back what the Agent resolved where only other refs changed, and your own
changes follow the Combine step's rules.
"""

from pathlib import Path

from fastapi.testclient import TestClient
from run_helpers import get_run, retry_run
from sqlmodel import Session
from test_blockers_resolve import Clash, blockers_step, clash, resolving  # noqa: F401
from test_combine_resolutions import until
from test_combine_steps import step_of
from test_join_steps import settle
from test_post_step_checks import accept
from test_several_blockers import BUILT, branch_of, stored

from cdeck.workflows.models import Run


def keys(run: dict) -> list[str]:
    return [s["key"] for s in run["steps"] if s["type"] == "blockers"]


# --- Retry ---------------------------------------------------------------------------------------


def test_a_retry_that_still_conflicts_has_an_agent_resolve_it_in_a_new_numbered_step(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt", outcome="cannot_resolve"), resolving("a.txt"))
    failed = clash.settled("failed")
    assert keys(failed) == ["cdeck:blockers"]

    assert retry_run(client, failed["id"]).status_code == 200
    done = settle(client, failed["id"], "completed")

    assert keys(done) == ["cdeck:blockers", "cdeck:blockers:2"]
    first, second = (step_of(done, key) for key in keys(done))
    # Each try keeps its history.
    assert (first["state"], first["failure_reason"]) == ("failed", "blockers_conflict")
    assert [a["state"] for a in first["attempts"]] == ["failed"]
    assert (second["state"], [a["state"] for a in second["attempts"]]) == (
        "succeeded",
        ["succeeded"],
    )
    # It stands before the step that changes files, and the Run's work begins after the merge.
    order = [s["key"] for s in done["steps"]]
    assert order.index("cdeck:blockers:2") + 1 == order.index("build")
    [merge] = [
        commit for commit in clash.git.messages if "An Agent resolved" in clash.git.messages[commit]
    ]
    assert stored(client, done).base == merge
    assert len(clash.calls()) >= 2


def test_a_second_retry_adds_a_third_step_and_the_earlier_ones_stay(
    client: TestClient, clash: Clash
) -> None:
    gave_up = resolving("a.txt", outcome="cannot_resolve")
    clash.begin({1: ["a.txt"]}, gave_up, gave_up, resolving("a.txt"))
    failed = clash.settled("failed")
    assert retry_run(client, failed["id"]).status_code == 200
    again = settle(client, failed["id"], "failed")
    assert keys(again) == ["cdeck:blockers", "cdeck:blockers:2"]

    assert retry_run(client, failed["id"]).status_code == 200
    done = settle(client, failed["id"], "completed")

    assert keys(done) == ["cdeck:blockers", "cdeck:blockers:2", "cdeck:blockers:3"]
    assert [step_of(done, key)["state"] for key in keys(done)] == ["failed", "failed", "succeeded"]


def test_a_retry_takes_the_limits_it_raises_for_the_attempts_of_the_new_step(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt", outcome="cannot_resolve"), resolving("a.txt"))
    failed = clash.settled("failed")

    assert retry_run(client, failed["id"], {"limits": {"minutes": 20}}).status_code == 200
    done = settle(client, failed["id"], "completed")

    [attempt] = step_of(done, "cdeck:blockers:2")["attempts"]
    assert attempt["limits"]["minutes"] == 20


def test_a_retry_after_you_merged_by_hand_starts_no_agent_and_adds_no_step(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt", outcome="cannot_resolve"))
    failed = clash.settled("failed")
    calls, steps = len(clash.calls()), len(failed["steps"])
    clash.git.merge_branch_into(
        clash.tmp_path, branch_of(client, clash.last), branch_of(client, clash.children[1])
    )
    mine = clash.git.head_of(Path(clash.path))

    assert retry_run(client, failed["id"]).status_code == 200
    done = settle(client, failed["id"], "completed")

    assert keys(done) == ["cdeck:blockers"]  # that of the try that failed
    assert blockers_step(done)["state"] == "failed"
    assert len(done["steps"]) == steps + 1  # the step that builds, which was never reached
    assert stored(client, done).base == mine
    assert len(clash.calls()) == calls + 1  # only the step that builds


# --- Accept --------------------------------------------------------------------------------------


def fail_on_refs(clash: Clash, path: str = "a.txt") -> dict:
    """Have a tag change while the Agent that resolves this file is at work, and the Run once it
    has failed for that.
    """
    clash.host.end(clash.last["task_id"])
    runs = clash.client.app.state.runs
    until(lambda: (runs.look(), clash.path)[1])  # once its Worktree is made
    file = Path(clash.path) / path
    until(lambda: (runs.look(), file.exists() and file.read_text() == "merged\n")[1])
    clash.git.make_tag(clash.tmp_path, "v1")
    (clash.tmp_path / f"on-{path}").touch()
    failed = settle(clash.client, clash.last["id"], "failed")
    step = blockers_step(failed)
    assert step["failure_reason"] == "refs_changed"
    assert step["can_accept"] is True and "Accepting puts" in step["accept_note"]
    assert clash.git.head_of(Path(clash.path)) == clash.end_of(0)
    return failed


def lingering(clash: Clash, path: str, **more) -> dict:
    return resolving(path, linger_until=str(clash.tmp_path / f"on-{path}"), **more)


def test_accept_after_refs_changed_puts_back_what_the_agent_resolved_and_the_run_goes_on(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, lingering(clash, "a.txt"))
    failed = fail_on_refs(clash)
    clash.git.collect_garbage()

    accepted = accept(client, failed["id"])

    assert accepted.status_code == 200, accepted.text
    done = settle(client, failed["id"], "completed")
    step = blockers_step(done)
    assert (step["state"], step["accepted"], step["can_accept"]) == ("succeeded", True, False)
    assert [a["state"] for a in step["attempts"]] == ["succeeded"]
    assert [c["ref"] for c in step["ref_changes"]] == ["refs/tags/v1"]  # still to look at
    assert keys(done) == ["cdeck:blockers"]
    [merge] = [
        commit for commit in clash.git.messages if "An Agent resolved" in clash.git.messages[commit]
    ]
    assert stored(client, done).base == merge
    assert clash.git.unfinished_work(clash.path) is None
    assert clash.git._files_of(merge)["a.txt"] == b"merged\n"
    assert done["gate"] is None


def test_accept_goes_on_to_the_merges_that_are_left(client: TestClient, clash: Clash) -> None:
    clash.begin({1: ["a.txt"], 2: ["b.txt"]}, lingering(clash, "a.txt"), resolving("b.txt"))
    failed = fail_on_refs(clash)

    assert accept(client, failed["id"]).status_code == 200

    done = settle(client, failed["id"], "completed")
    step = blockers_step(done)
    assert [a["state"] for a in step["attempts"]] == ["succeeded", "succeeded"]
    shown = step["resolutions"]["resolutions"]
    assert [[f["path"] for f in r["files"]] for r in shown] == [["a.txt"], ["b.txt"]]
    for blocker in (1, 2):
        assert clash.git.branch_contains(
            str(clash.tmp_path), branch_of(client, clash.last), clash.end_of(blocker)
        )


def parent_ended(client: TestClient, run: dict) -> None:
    with Session(client.app.state.engine) as db:
        parent = db.get(Run, stored(client, run).parent_run_id)
        assert parent is not None
        parent.state = "completed"
        db.add(parent)
        db.commit()


def test_accept_is_unavailable_whenever_retry_is(client: TestClient, clash: Clash) -> None:
    clash.begin({1: ["a.txt"]}, lingering(clash, "a.txt"))
    failed = fail_on_refs(clash)
    parent_ended(client, failed)

    retried = retry_run(client, failed["id"])
    accepted = accept(client, failed["id"])

    assert (retried.status_code, retried.json()["reason"]) == (409, "run_not_retryable")
    assert (accepted.status_code, accepted.json()["reason"]) == (409, "run_not_retryable")
    assert get_run(client, failed["id"])["state"] == "failed"


def test_accept_of_a_child_runs_own_step_still_works_once_its_parent_ended(
    client: TestClient, clash: Clash
) -> None:
    """Only Accept on `cdeck:blockers` follows Retry's rule on the Parent Run: on the Child Run's
    own steps it is offered as it was before.
    """
    held = clash.tmp_path / "on-build"
    clash.begin({1: ["a.txt"]}, resolving("a.txt"), {**BUILT, "linger_until": str(held)})
    clash.host.end(clash.last["task_id"])

    def building() -> bool:
        clash.client.app.state.runs.look()
        steps = get_run(client, clash.last["id"])["steps"]  # `build` is made once merged
        return any(
            a["state"] == "running" for s in steps if s["key"] == "build" for a in s["attempts"]
        )

    until(building)
    clash.git.make_tag(clash.tmp_path, "v1")
    held.touch()
    failed = settle(client, clash.last["id"], "failed")
    build = step_of(failed, "build")
    assert (build["failure_reason"], build["can_accept"]) == ("refs_changed", True)
    parent_ended(client, failed)

    accepted = accept(client, failed["id"])

    assert accepted.status_code == 200, accepted.text
    done = settle(client, failed["id"], "completed")
    assert (step_of(done, "build")["state"], step_of(done, "build")["accepted"]) == (
        "succeeded",
        True,
    )


def test_accept_is_not_offered_for_a_conflict_the_agent_gave_up(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, resolving("a.txt", outcome="cannot_resolve"))
    failed = clash.settled("failed")

    assert blockers_step(failed)["can_accept"] is False
    assert accept(client, failed["id"]).status_code == 409


# --- What you change while the step waits ---------------------------------------------------------


def attempt_running(clash: Clash) -> bool:
    clash.client.app.state.runs.look()
    steps = get_run(clash.client, clash.last["id"])["steps"]
    return any(
        a["state"] == "running" for s in steps if s["type"] == "blockers" for a in s["attempts"]
    )


def waits_for_its_turn(clash: Clash, *agents: dict) -> None:
    """The first Conflict is resolved, and the second waits for a place under the cap, which is
    when you may change the branch.
    """
    runs = clash.client.app.state.runs
    clash.begin({1: ["a.txt"], 2: ["b.txt"]}, *agents)
    clash.host.end(clash.last["task_id"])
    until(lambda: attempt_running(clash))

    def one_place_less() -> None:
        runs._agent_step_limit = 0

    clash.git.during_merge = one_place_less
    until(lambda: (runs.look(), get_run(clash.client, clash.last["id"])["queued_for"])[1] == "cap")


def test_a_commit_of_yours_while_the_step_waits_is_kept_and_nothing_is_put_back_past_it(
    client: TestClient, clash: Clash
) -> None:
    waits_for_its_turn(clash, resolving("a.txt"), resolving("b.txt", outcome="cannot_resolve"))
    clash.git.commit(Path(clash.path))
    mine = clash.git.head_of(Path(clash.path))
    client.app.state.runs._agent_step_limit = 1

    failed = settle(client, clash.last["id"], "failed")

    step = blockers_step(failed)
    assert step["failure_reason"] == "blockers_conflict"
    # The Agent resolved the second merge above your commit, which is kept when it all goes back.
    head = clash.git.head_of(Path(clash.path))
    assert head != clash.end_of(0)
    assert clash.git.commit_contains(clash.path, head, mine)
    assert clash.git.unfinished_work(clash.path) is None


def test_a_commit_of_yours_while_the_step_waits_is_merged_onto(
    client: TestClient, clash: Clash
) -> None:
    waits_for_its_turn(clash, resolving("a.txt"), resolving("b.txt"))
    clash.git.commit(Path(clash.path))
    mine = clash.git.head_of(Path(clash.path))
    client.app.state.runs._agent_step_limit = 1

    done = settle(client, clash.last["id"], "completed")

    assert blockers_step(done)["state"] == "succeeded"
    branch = branch_of(client, clash.last)
    assert clash.git.branch_contains(str(clash.tmp_path), branch, mine)
    assert stored(client, done).base != mine


def test_files_you_leave_while_the_step_waits_fail_it_with_worktree_dirty(
    client: TestClient, clash: Clash
) -> None:
    waits_for_its_turn(clash, resolving("a.txt"), resolving("b.txt"))
    (Path(clash.path) / "mine.txt").write_text("mine")
    client.app.state.runs._agent_step_limit = 1

    failed = settle(client, clash.last["id"], "failed")

    assert blockers_step(failed)["failure_reason"] == "worktree_dirty"
    assert (Path(clash.path) / "mine.txt").read_text() == "mine"  # left alone
    assert "Parent" not in blockers_step(failed)["failure_message"]


def test_any_other_move_of_the_branch_fails_the_step_with_branch_moved(
    client: TestClient, clash: Clash
) -> None:
    waits_for_its_turn(clash, resolving("a.txt"), resolving("b.txt"))
    clash.git.switch_branch(Path(clash.path), "elsewhere")
    before = clash.git.branches_of(clash.tmp_path)
    client.app.state.runs._agent_step_limit = 1

    failed = settle(client, clash.last["id"], "failed")

    step = blockers_step(failed)
    assert step["failure_reason"] == "branch_moved"
    assert "Parent" not in step["failure_message"]
    assert clash.git.branches_of(clash.tmp_path) == before  # nothing was reset
