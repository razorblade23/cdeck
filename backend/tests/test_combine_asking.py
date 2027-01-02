# ruff: noqa: F811  (the `parent` fixture is imported, and the tests take it by name)
"""An Agent that resolves a Combine step's Conflicts asks you where the two sides contradict each
other (ADR-0038): the Run is Asking with nothing half merged, and goes on with your Answer.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatched, get_run, retry_run
from test_combine_resolutions import (  # noqa: F401  (`parent` is a fixture)
    CANNOT,
    GATE,
    RESOLVE,
    Parent,
    parent,
    resolving,
    until,
)
from test_combine_steps import ended, go, step_of
from test_delegate_steps import children_commit  # noqa: F401  (an autouse fixture)
from test_gate_steps import answer as answer_gate
from test_join_steps import settle
from test_run_notifications import sent
from test_run_restarts import restarted
from test_start import start, started
from test_steering import steer_request
from test_sync import REPO
from test_web_push import register
from track_helpers import assess, lanes
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.git import GitError

MERGING = """\
version: 1
projects: [{project}]
steps:
  - {{id: craft, type: agent, prompt: Craft it.}}
  - {{id: merge, type: merge}}
"""


class Stopped(Exception):
    """cdeck stopped right here."""


def cancel(parent: Parent) -> dict:
    assert parent.client.post(f"/api/runs/{parent.id}/cancel").status_code == 200
    return parent.run


def is_back(parent: Parent) -> bool:
    return (
        parent.head == parent.start
        and parent.git.unfinished_work(str(parent.path)) is None
        and parent.git.branch_of(parent.path) == parent.branch
    )


def wait_for_a_place(parent: Parent) -> None:
    """Let the step come to the first merge that conflicts, with no place for an Agent."""
    parent.client.app.state.runs._agent_step_limit = 0
    parent.release()
    until(lambda: (parent.client.app.state.runs.look(), parent.run["queued_for"])[1] == "cap")


def let_it_start(parent: Parent) -> None:
    parent.client.app.state.runs._agent_step_limit = 1


def agent_at_work(parent: Parent, calls: int = 1) -> None:
    parent.release()
    runs = parent.client.app.state.runs
    until(lambda: (runs.look(), len(parent.calls()))[1] == calls)


def message_of(parent: Parent) -> str:
    return step_of(parent.run, "combine")["failure_message"] or ""


def look(parent: Parent) -> Callable[[], object]:
    return parent.client.app.state.runs.look


def stop_after_put_back(parent: Parent) -> Callable[[], bool]:
    """Have git's stand-in raise `Stopped` once, as it has done its put back: what git did is
    there, and what cdeck was to save afterwards is not, as when cdeck stops right there. Whether
    that has happened.
    """
    real, stopped = parent.git.put_back, []

    def put_back_then_stop(*args, **kwargs):
        parent.git.put_back = real
        real(*args, **kwargs)
        stopped.append(True)
        raise Stopped()

    parent.git.put_back = put_back_then_stop
    return lambda: bool(stopped)


QUESTION = "Keep the cache or drop it? I recommend to keep it."


def asks(questions: str = QUESTION, **more) -> dict:
    """An Agent that has begun to edit, and then asks."""
    given = {"outcome": "asking", "files": [], "reason": "", "questions": questions}
    return {
        "write_files": {"a.txt": "half\n", "stray.txt": "x\n"},
        "lines": [stand_in_claude.init(), stand_in_claude.result(given)],
        **more,
    }


def reply(client: TestClient, run: dict, choice: str = "answer", text: str | None = None):
    body = {"attempt_id": run["asking"]["attempt_id"], "choice": choice, "text": text}
    return client.post(f"/api/runs/{run['id']}/asking", json=body)


def answered(parent: Parent, text: str, client: TestClient | None = None) -> None:
    client = client or parent.client
    response = reply(client, get_run(client, parent.id), text=text)
    assert response.status_code == 200, response.text


def carried_on(parent: Parent) -> dict:
    """The Combine step once you carried on without answering."""
    response = reply(parent.client, parent.run, "carry_on")
    assert response.status_code == 200, response.text
    return step_of(response.json(), "combine")


def asking(parent: Parent, *after: dict, resolved_before: bool = False, **more) -> dict:
    """A Run whose Agent asked about the Conflict of the second child, after one that was resolved
    for the first if `resolved_before`, and the Agents that follow.
    """
    parent.begin(*([resolving("z.txt")] if resolved_before else []), asks(), *after, **more)
    if resolved_before:
        parent.conflict(0, "z.txt")
    parent.conflict(1, "a.txt")
    return parent.settled("asking")


def is_clean(parent: Parent) -> bool:
    return not parent.git.merging and parent.git.unfinished_work(str(parent.path)) is None


def holds(parent: Parent, child: int) -> bool:
    return parent.git.commit_contains(str(parent.tmp_path), parent.head, parent.tips[child])


# --- asking -------------------------------------------------------------------------------------


@pytest.mark.parametrize("resolved_before", [False, True])
def test_an_agent_that_asks_leaves_the_branch_as_just_before_that_merge(
    client: TestClient, parent: Parent, push_sender: FakePushSender, resolved_before: bool
) -> None:
    register(client)

    run = asking(parent, resolved_before=resolved_before)

    combine = step_of(run, "combine")
    assert (combine["state"], combine["output"]) == ("waiting", None)
    attempt = combine["attempts"][-1]
    assert (attempt["state"], attempt["questions"], attempt["answer"]) == (
        "succeeded",
        QUESTION,
        None,
    )
    assert run["asking"] == {
        "step_key": "combine",
        "attempt_id": attempt["id"],
        "questions": QUESTION,
        "carry_on_fails": True,
    }
    assert is_clean(parent)
    assert not (parent.path / "stray.txt").exists() and not (parent.path / "a.txt").exists()
    assert (holds(parent, 0), holds(parent, 1)) == (True, False)
    if resolved_before:
        assert [parent.head] == list(parent.git.messages)
        assert (parent.path / "z.txt").read_text() == "merged\n"
    [item] = client.get("/api/desk").json()["needs_you"]
    assert (item["run_id"], item["has_questions"]) == (parent.id, True)
    until(
        lambda: any(m["event"] == "asking" and m["run_id"] == parent.id for m in sent(push_sender))
    )
    assert start(client, parent.task_id).status_code == 200


def test_the_prompt_says_when_to_ask(parent: Parent) -> None:
    asking(parent)
    [call] = parent.calls()
    prompt = " ".join(call["stdin"].split())
    for rule in ("contradict each other", "Never ask", "touch the same lines", "you recommend"):
        assert rule in prompt


@pytest.mark.parametrize(
    ("agent", "reason"),
    [
        pytest.param(
            asks(write_files={"a.txt": "x", "sub/.claude/settings.json": "{}"}),
            "nested_configuration_changed",
            id="configuration",
        ),
        pytest.param(asks("  "), "combine_conflict", id="no question"),
    ],
)
def test_a_failure_beats_a_question(parent: Parent, agent: dict, reason: str) -> None:
    parent.begin(agent)
    parent.conflict(1, "a.txt")

    failed = parent.failed()

    assert failed["failure_reason"] == reason
    assert (failed["attempts"][0]["state"], failed["attempts"][0]["questions"]) == ("failed", None)


def test_an_agent_that_moved_the_branch_and_asks_fails_the_step(
    parent: Parent, tmp_path: Path
) -> None:
    carry_on = tmp_path / "carry-on"
    parent.begin(asks(linger_until=str(carry_on)))
    parent.conflict(1, "a.txt")
    agent_at_work(parent)
    parent.git.commit(parent.path)
    carry_on.touch()

    assert parent.failed()["failure_reason"] == "branch_moved"


def test_a_merge_that_cannot_be_undone_fails_the_step(parent: Parent) -> None:
    parent.begin(asks())
    parent.conflict(1, "a.txt")
    parent.git.put_back_fails = True

    failed = step_of(parent.settled("failed"), "combine")

    assert failed["failure_reason"] == "branch_not_restored"
    assert parent.start in failed["failure_message"]


# --- the Answer ---------------------------------------------------------------------------------


def test_an_answer_resolves_the_same_conflict_anew_and_the_step_goes_on_to_one_gate(
    client: TestClient, parent: Parent
) -> None:
    run = asking(
        parent,
        resolving("a.txt"),
        resolving("c.txt"),
        resolved_before=True,
        resolve=RESOLVE.replace("{}", "{limits: {minutes: 7, usd: 2}}"),
    )
    parent.conflict(2, "c.txt")

    assert reply(client, run, "recommended", "But not {{ task }}.").status_code == 200
    at_gate = settle(client, parent.id, "at_gate")

    attempts = step_of(at_gate, "combine")["attempts"]
    files = [a["merge"]["files"] for a in attempts]
    assert files == [["z.txt"], ["a.txt"], ["a.txt"], ["c.txt"]]
    assert [a["limits"] for a in attempts] == [{"minutes": 7, "usd": 2, "turns": None}] * 4
    assert len({a["conversation_id"] for a in attempts}) == 4
    said = "Go with recommended\n\nBut not {{ task }}."
    assert [a["answer"] for a in attempts] == [None, said, None, None]
    # The later merge's Agent is told too, and which merge it was about.
    about = f"about merging {parent.child_branches[1]} onto {parent.branch}"
    for call in parent.calls()[2:]:
        prompt = call["stdin"]
        assert f"Round 1 ({about}), you asked:\n{QUESTION}" in prompt
        assert f"Round 1 ({about}), they answered:\n{said}" in prompt
    assert "Round 1" not in parent.calls()[1]["stdin"]
    assert len([s for s in at_gate["steps"] if s["key"].startswith("cdeck:")]) == 1
    for path in ("z.txt", "a.txt", "c.txt"):
        assert f"kept both sides of {path}" in at_gate["gate"]["message"]
    go(client, at_gate)
    resolved = step_of(parent.settled("completed"), "combine")["output"]["resolved"]
    assert [r["files"] for r in resolved] == [["z.txt"], ["a.txt"], ["c.txt"]]


def test_later_attempts_are_told_of_steering_with_the_merge_it_was_about(
    client: TestClient, parent: Parent
) -> None:
    def steered(agent: dict) -> dict:
        lines = agent["lines"]
        return {**agent, "lines": lines[:1], "steering": [{"lines": lines[1:]}]}

    parent.begin(steered(resolving("z.txt")), steered(asks()), resolving("a.txt"))
    parent.conflict(0, "z.txt")
    parent.conflict(1, "a.txt")
    parent.release()

    for number, text in enumerate(("Prefer theirs.", "Mind the docs.")):

        def steerable(number: int = number) -> list[dict]:
            look(parent)()
            made = step_of(parent.run, "combine")["attempts"][number:]
            return [a for a in made if a["can_steer"]]

        until(steerable)
        [attempt] = steerable()
        assert steer_request(client, parent.id, text, attempt["id"]).status_code == 200
    settle(client, parent.id, "asking")
    answered(parent, "Keep it.")
    settle(client, parent.id, "at_gate")

    prompt = parent.calls()[-1]["stdin"]
    for number, text in enumerate(("Prefer theirs.", "Mind the docs.")):
        about = f"about merging {parent.child_branches[number]} onto {parent.branch}"
        assert f"Steering message {number + 1} (delivered, {about}):\n{text}" in prompt
    assert prompt.index("Keep it.") < prompt.index("Prefer theirs.")


def test_several_rounds_on_one_conflict_and_on_another(client: TestClient, parent: Parent) -> None:
    asking(parent, asks("And then?"), resolving("a.txt"), asks("What of c?"), resolving("c.txt"))
    parent.conflict(2, "c.txt")

    for question, text in (
        (QUESTION, "Keep it."),
        ("And then?", "Log it."),
        ("What of c?", "Drop c."),
    ):
        run = settle(client, parent.id, "asking")
        assert run["asking"]["questions"] == question
        assert is_clean(parent)
        answered(parent, text)
    at_gate = settle(client, parent.id, "at_gate")

    prompt = parent.calls()[-1]["stdin"]
    for number, (text, child) in enumerate((("Keep it.", 1), ("Log it.", 1), ("Drop c.", 2)), 1):
        about = f"about merging {parent.child_branches[child]} onto {parent.branch}"
        assert f"Round {number} ({about}), they answered:\n{text}" in prompt
    go(client, at_gate)
    parent.settled("completed")


def test_the_new_attempt_waits_its_turn_and_for_your_session(
    client: TestClient, session_host: FakeSessionHost, parent: Parent
) -> None:
    asking(parent, resolving("a.txt"))
    started(client, parent.task_id)
    answered(parent, "Keep it.")
    until(lambda: (look(parent)(), parent.run["queued_for"])[1] == "session")
    client.app.state.runs._agent_step_limit = 0
    session_host.end(parent.task_id)
    until(lambda: (look(parent)(), parent.run["queued_for"])[1] == "cap")
    assert is_clean(parent)
    let_it_start(parent)
    settle(client, parent.id, "at_gate")


def test_a_questions_second_answer_is_refused(client: TestClient, parent: Parent) -> None:
    run = asking(parent, asks("And then?"))
    answered(parent, "Keep it.")
    assert reply(client, run, text="Drop it.").json()["reason"] == "run_not_asking"
    settle(client, parent.id, "asking")
    assert reply(client, run, "carry_on").json()["reason"] == "questions_superseded"


# --- carrying on without answering, and Cancel ----------------------------------------------------


@pytest.mark.parametrize("resolved_before", [False, True])
def test_carrying_on_without_answering_fails_the_step_and_puts_the_branch_back(
    client: TestClient, parent: Parent, resolved_before: bool
) -> None:
    asking(parent, resolving("z.txt"), resolving("a.txt"), resolved_before=resolved_before)

    combine = carried_on(parent)

    assert parent.run["state"] == "failed"
    assert (combine["state"], combine["failure_reason"]) == ("failed", "combine_conflict")
    for named in ("without answering", parent.child_branches[1], parent.start):
        assert named in combine["failure_message"]
    assert is_back(parent)
    assert combine["attempts"][-1]["questions"] == QUESTION
    if resolved_before:
        assert retry_run(client, parent.id).status_code == 200
        settle(client, parent.id, "at_gate")


def test_a_cancel_while_asking_puts_the_branch_back(parent: Parent) -> None:
    asking(parent, resolved_before=True)
    assert cancel(parent)["state"] == "cancelled"
    assert step_of(parent.run, "combine")["state"] == "cancelled"
    assert is_back(parent)


def test_a_task_done_while_asking_has_its_branch_put_back(
    client: TestClient, parent: Parent
) -> None:
    asking(parent, resolved_before=True)
    for task_id in (*(c["task_id"] for c in parent.children), parent.task_id):
        moved(client, task_id, "done")
    until(lambda: (look(parent)(), not parent.path.exists())[1])
    assert parent.git.branches_of(parent.tmp_path)[parent.branch] == parent.start


# --- what you do to the branch while the Run is Asking --------------------------------------------


@pytest.mark.parametrize("resolved_before", [False, True])
def test_a_conflict_you_resolved_yourself_starts_no_agent(
    client: TestClient, parent: Parent, resolved_before: bool
) -> None:
    asking(parent, resolved_before=resolved_before)
    parent.git.merge_branch_into(parent.tmp_path, parent.branch, parent.child_branches[1])
    mine, calls = parent.head, len(parent.calls())

    answered(parent, "I did it.")

    if resolved_before:  # which no Gate has shown yet
        at_gate = settle(client, parent.id, "at_gate")
        assert "kept both sides of z.txt" in at_gate["gate"]["message"]
        go(client, at_gate)
    done = settle(client, parent.id, "completed")
    resolved = step_of(done, "combine")["output"]["resolved"]
    assert [r["files"] for r in resolved] == ([["z.txt"]] if resolved_before else [])
    assert len(parent.calls()) == calls
    assert parent.git.commit_contains(str(parent.tmp_path), parent.head, mine)
    assert all(holds(parent, child) for child in range(3))


@pytest.mark.parametrize("ending", ["carry on", "cancel"])
def test_your_commit_made_while_asking_is_left_alone(
    client: TestClient, parent: Parent, ending: str
) -> None:
    asking(parent, resolving("a.txt"), resolved_before=True)
    parent.git.commit(parent.path)
    mine = parent.head

    if ending == "carry on":
        carried_on(parent)
    else:
        cancel(parent)

    assert parent.head == mine
    said = message_of(parent)
    assert "alone" in said and parent.start in said
    if ending == "cancel":
        return
    assert "a Retry shows it At a Gate" in said and parent.child_branches[0] in said
    parent.git.merge_branch_into(parent.tmp_path, parent.branch, parent.child_branches[1])
    assert retry_run(client, parent.id).status_code == 200
    at_gate = settle(client, parent.id, "at_gate")
    assert "kept both sides of z.txt" in at_gate["gate"]["message"]
    assert len(parent.calls()) == 2


@pytest.mark.parametrize("queued", [False, True])
@pytest.mark.parametrize("ending", ["no", "cancel", "failure", "asks again"])
def test_after_an_answer_nothing_is_put_back_past_your_commit(
    client: TestClient, parent: Parent, ending: str, queued: bool
) -> None:
    follows = {"failure": CANNOT, "asks again": asks("And then?")}.get(
        ending, resolving("a.txt", "b.txt")
    )
    asking(parent, follows, resolved_before=True)
    parent.conflict(1, "a.txt", "b.txt")
    if queued:  # the commit is made once the Answer is given
        answered(parent, "Keep it.")
        wait_for_a_place(parent)
    parent.git.commit(parent.path)
    mine = parent.head
    if queued:
        let_it_start(parent)
    else:
        answered(parent, "Keep it.")

    if ending == "failure":
        settle(client, parent.id, "failed")
    elif ending == "asks again":
        settle(client, parent.id, "asking")
        assert parent.head == mine and is_clean(parent)
        carried_on(parent)
    else:
        at_gate = settle(client, parent.id, "at_gate")
        for path in ("z.txt", "a.txt"):
            assert f"kept both sides of {path}" in at_gate["gate"]["message"]
        [no] = [e["effect"] for e in at_gate["gate"]["effects"] if e["answer"] == "no"]
        assert mine[:8] in no and parent.start[:8] in no
        if ending == "no":
            assert answer_gate(client, parent.id, "no").status_code == 200
        else:
            cancel(parent)

    assert parent.head == mine and is_clean(parent)
    assert mine in message_of(parent) and parent.start in message_of(parent)
    if ending in ("failure", "asks again"):
        assert "a Retry shows it At a Gate" in message_of(parent)


def test_a_merge_of_cdecks_that_you_went_back_to_is_not_taken_for_your_commit(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(resolving("b.txt"), asks(), resolving("b.txt"), CANNOT)
    parent.conflict(1, "b.txt")
    parent.conflict(2, "a.txt", "b.txt")
    parent.settled("asking")
    # You drop what the Agent resolved, which leaves the first child, merged by cdeck.
    parent.git.put_back(str(parent.path), parent.git._parents[parent.head])
    assert holds(parent, 0) and not holds(parent, 1)

    answered(parent, "Keep it.")

    settle(client, parent.id, "failed")
    assert is_back(parent)


def test_your_commit_of_an_earlier_try_is_still_yours_after_a_retry(
    client: TestClient, parent: Parent
) -> None:
    asking(parent, resolving("a.txt"), CANNOT, asks(), CANNOT)
    parent.conflict(2, "c.txt")
    parent.git.commit(parent.path)
    mine = parent.head
    answered(parent, "Keep it.")
    settle(client, parent.id, "failed")
    assert parent.head == mine  # to which cdeck moved the branch
    parent.git.put_back(str(parent.path), parent.start)
    assert retry_run(client, parent.id).status_code == 200
    settle(client, parent.id, "asking")
    parent.git.put_back(str(parent.path), mine)

    answered(parent, "Keep it.")

    settle(client, parent.id, "failed")
    assert parent.head == mine


def test_a_resolution_you_went_back_to_is_not_said_to_stay_once_it_is_put_back(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(resolving("z.txt"), resolving("b.txt"), asks(), CANNOT)
    for child, path in enumerate(("z.txt", "b.txt", "a.txt")):
        parent.conflict(child, path)
    parent.settled("asking")
    parent.git.put_back(str(parent.path), parent.git._parents[parent.head])
    assert holds(parent, 0) and not holds(parent, 1)

    answered(parent, "Keep it.")

    settle(client, parent.id, "failed")
    assert is_back(parent)
    assert "Retry" not in message_of(parent)


def test_a_check_that_fails_for_a_moment_moves_nothing_put_back_later(
    client: TestClient, parent: Parent, monkeypatch: pytest.MonkeyPatch
) -> None:
    asking(parent, CANNOT, resolved_before=True)
    parent.conflict(1, "a.txt", "b.txt")
    unfinished_work, failures = parent.git.unfinished_work, []

    def failing_once(worktree: str) -> str | None:
        if not failures:
            failures.append(worktree)
            return "its state can't be checked: git timed out"
        return unfinished_work(worktree)

    monkeypatch.setattr(parent.git, "unfinished_work", failing_once)
    answered(parent, "Keep it.")

    settle(client, parent.id, "failed")
    assert failures and is_back(parent)


@pytest.mark.parametrize("ending", ["answer", "carry on", "cancel"])
@pytest.mark.parametrize("change", ["file", "other branch"])
def test_what_else_you_changed_while_asking_is_not_lost(
    client: TestClient, parent: Parent, change: str, ending: str
) -> None:
    asking(parent, resolved_before=True)
    if change == "file":
        (parent.path / "mine.txt").write_text("mine")
    else:
        parent.git.switch_branch(parent.path, "mine")
    before = parent.git.branches_of(parent.tmp_path)

    if ending == "answer":
        answered(parent, "Keep it.")
        failed = step_of(settle(client, parent.id, "failed"), "combine")
        wrong = "worktree_dirty" if change == "file" else "branch_moved"
        assert failed["failure_reason"] == wrong
    elif ending == "carry on":
        carried_on(parent)
    else:
        cancel(parent)

    assert parent.git.branches_of(parent.tmp_path) == before
    if change == "file":
        assert (parent.path / "mine.txt").read_text() == "mine"
    assert "alone" in message_of(parent) and parent.start in message_of(parent)


def test_a_worktree_removed_while_asking_is_made_again_for_the_answer(
    client: TestClient, parent: Parent
) -> None:
    asking(parent, resolving("a.txt"), resolved_before=True)
    removed = client.delete(f"/api/tasks/{parent.task_id}/worktree")
    assert removed.status_code in (200, 204), removed.text

    answered(parent, "Keep it.")

    at_gate = settle(client, parent.id, "at_gate")
    for path in ("z.txt", "a.txt"):
        assert f"kept both sides of {path}" in at_gate["gate"]["message"]


# --- cdeck stopping -----------------------------------------------------------------------------


def stopped_in_the_put_back(parent: Parent, *after: dict) -> None:
    parent.begin(resolving("z.txt"), asks(), *after)
    parent.conflict(0, "z.txt")
    parent.conflict(1, "a.txt")
    parent.release()
    stopped = stop_after_put_back(parent)
    until(lambda: (look(parent)(), stopped())[1])


@pytest.mark.parametrize("ending", ["answer", "cancel"])
def test_a_merge_being_undone_as_cdeck_stopped_is_seen_through(
    client: TestClient, parent: Parent, ending: str
) -> None:
    stopped_in_the_put_back(parent, resolving("a.txt"))
    (parent.path / "a.txt").write_text("left over")  # as if it had not come to this file yet
    parent.git.move_tag(parent.tmp_path)  # not the Attempt's doing
    assert start(client, parent.task_id).json()["reason"] == "task_has_step_running"

    if ending == "cancel":
        cancel(parent)
        until(lambda: (look(parent)(), is_back(parent))[1])
        return
    run = settle(client, parent.id, "asking")
    assert run["asking"]["questions"] == QUESTION
    assert is_clean(parent) and [parent.head] == list(parent.git.messages)
    answered(parent, "Keep it.")
    settle(client, parent.id, "at_gate")


@pytest.mark.parametrize("ending", ["carry on", "cancel"])
def test_your_commit_after_cdeck_stopped_undoing_a_merge_is_kept(
    client: TestClient, parent: Parent, ending: str
) -> None:
    stopped_in_the_put_back(parent)
    parent.git.commit(parent.path)
    mine = parent.head

    if ending == "cancel":
        cancel(parent)
        until(lambda: (look(parent)(), message_of(parent))[1])
    else:
        settle(client, parent.id, "asking")
        assert parent.head == mine
        carried_on(parent)

    assert parent.head == mine and parent.start in message_of(parent)


def test_a_git_that_fails_for_a_moment_loses_no_question(
    client: TestClient, parent: Parent, monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped_in_the_put_back(parent)

    def unreadable(directory: str) -> dict[str, str]:
        raise GitError("git timed out")

    with monkeypatch.context() as patched:
        patched.setattr(parent.git, "refs", unreadable)
        look(parent)()
    assert parent.run["state"] == "running"

    assert settle(client, parent.id, "asking")["asking"]["questions"] == QUESTION
    assert is_clean(parent)


def test_carrying_on_as_cdeck_stopped_is_seen_through(parent: Parent) -> None:
    asking(parent, resolved_before=True)
    stop_after_put_back(parent)
    with pytest.raises(Stopped):
        reply(parent.client, parent.run, "carry_on")

    assert is_back(parent)  # git did it, and the database did not hear of it
    assert parent.run["state"] == "asking"

    combine = carried_on(parent)  # which finds it back, and fails the step

    assert parent.run["state"] == "failed" and is_back(parent)
    assert "without answering" in combine["failure_message"]


@pytest.mark.parametrize("ending", ["answer", "cancel"])
def test_another_cdeck_finds_the_run_asking_and_nothing_half_merged(
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
    ending: str,
) -> None:
    asking(parent, resolving("a.txt"), resolved_before=True)
    before = parent.head

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        again.app.state.runs.look()
        assert get_run(again, parent.id)["asking"]["questions"] == QUESTION
        assert parent.head == before and is_clean(parent)
        if ending == "cancel":
            assert again.post(f"/api/runs/{parent.id}/cancel").status_code == 200
            assert is_back(parent)
            return
        answered(parent, "Keep it.", again)
        at_gate = settle(again, parent.id, "at_gate")
        assert at_gate["gate"]["step_key"] == GATE


@pytest.mark.parametrize("retried", [False, True], ids=["cancelled", "retried"])
def test_a_branch_left_with_a_childs_work_still_waits_for_that_childs_track(
    client: TestClient, parent: Parent, github: FakeGitHub, workflows: Path, retried: bool
) -> None:
    github.add_repo(REPO)
    asking(parent, resolved_before=True)
    parent.git.commit(parent.path)
    if retried:  # and the Retry fails before it has merged anything
        carried_on(parent)
        (parent.path / "stray.txt").write_text("not committed")
        assert retry_run(client, parent.id).status_code == 200
        settle(client, parent.id, "failed")
    else:
        cancel(parent)
    assert parent.head != parent.start  # it holds your commit, and the first child's work
    asked_for_its_track(client, parent, workflows)


def test_a_branch_kept_by_a_task_done_at_the_gate_still_waits_for_each_childs_track(
    client: TestClient, parent: Parent, github: FakeGitHub, workflows: Path
) -> None:
    github.add_repo(REPO)
    parent.begin(resolving("a.txt"))
    parent.conflict(1, "a.txt")
    parent.settled("at_gate")
    merged = parent.head
    for task_id in (*(c["task_id"] for c in parent.children), parent.task_id):
        moved(client, task_id, "done")
    assert parent.run["cancelled_by"] == "task_done"
    assert parent.git.branches_of(parent.tmp_path)[parent.branch] == merged != parent.start
    moved(client, parent.task_id, "later")

    asked_for_its_track(client, parent, workflows)

    before = len(github.writes)
    later = ended(client, dispatched(client, parent.task_id, "later")["id"])
    merge = step_of(later, "merge")
    assert merge["state"] == "skipped", merge
    assert "is on the hold Track" in merge["skip_reason"]
    assert github.writes[before:] == []


def asked_for_its_track(client: TestClient, parent: Parent, workflows: Path) -> None:
    """A later Run may merge the branch until the first child's Track no longer allows it."""
    project_id = parent.run["project_id"]
    updated(client, project_id, github_repo=REPO, merge_without_you=True)
    lanes(client, project_id)
    [named] = [p["name"] for p in client.get("/api/projects").json() if p["id"] == project_id]
    write_workflow(workflows, "later", MERGING.format(project=named))
    task_id = parent.run["task_id"]
    assert assess(client, task_id).status_code == 200
    found = client.get(f"/api/projects/{project_id}/tasks").json()
    children = sorted((t for t in found if t["parent_id"] == task_id), key=lambda t: t["id"])
    for child in children:
        assert assess(client, child["id"]).status_code == 200
    sheet = f"/api/tasks/{task_id}/workflows/later/sheet"
    assert client.get(sheet).json().get("merges_without_you") is True, client.get(sheet).text

    assert assess(client, children[0]["id"], effort="large").status_code == 200

    assert client.get(sheet).json()["merges_without_you"] is False
