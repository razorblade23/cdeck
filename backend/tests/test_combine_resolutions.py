"""An Agent resolves the Conflicts a Combine step with `resolve` meets, and a Gate that cdeck adds
holds the Run until you answer `go` or `no` (ADR-0038).
"""

import time
from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import GOOD_OUTPUT, dispatched, get_run, retry_run
from test_combine_steps import (
    BUILT,
    COMBINE,
    LINK,
    LOOK,
    branch_of_task,
    end_commit_of,
    go,
    hold_by_a_session,
    step_of,
    tips_of_children,
)
from test_delegate_steps import (
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
)
from test_gate_steps import answer
from test_join_steps import settle
from test_plan_hold import hold, reporting_session
from test_queue_order import ranked, task_of_kind
from test_run_notifications import sent
from test_steering import steer_request
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow

RESOLVE = COMBINE.replace("join: wait}", "join: wait, resolve: {}}")
TELL = (
    '  - {id: tell, type: gate, message: "{{ combine.tip }}\\n{{ combine.resolved }}", '
    "answers: [done]}\n"
)
GATE = "cdeck:combine:combine"


def resolving(
    *paths: str, write: dict[str, str] | None = None, outcome: str = "resolved", **more
) -> dict:
    """An Agent that writes these files (each of `paths`, unless told) and says why for `paths`."""
    given = {
        "outcome": outcome,
        "files": [{"path": path, "reason": f"kept both sides of {path}"} for path in paths],
        "reason": "" if outcome == "resolved" else "the two sides contradict each other",
        "questions": "",
    }
    return {
        "write_files": {path: "merged\n" for path in paths} if write is None else write,
        "lines": [stand_in_claude.init(), stand_in_claude.result(given)],
        **more,
    }


def until(check: Callable[[], object], timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "it did not happen"
        time.sleep(0.05)


class Parent:
    """A Parent Run whose three children are done and whose Combine step is held by a Session."""

    def __init__(self, client, git, session_host, tmp_path, workflows, claude) -> None:
        self.client, self.git, self.host = client, git, session_host
        self.tmp_path, self.workflows, self.claude = tmp_path, workflows, claude

    def begin(self, *agents: dict, resolve: str = RESOLVE, after: str = "") -> None:
        self.project, run = delegating(
            self.client,
            self.tmp_path,
            self.workflows,
            self.claude,
            *(BUILT, BUILT, BUILT, *agents),
            after=LINK + resolve + after,
        )
        self.id, self.task_id = run["id"], run["task_id"]
        self.path, waiting = hold_by_a_session(self.client, self.host, run)
        self.branch = self.git.branch_of(self.path)
        self.start, self.held = self.head, True
        self.tips = tips_of_children(self.client, self.git, self.tmp_path, waiting)
        self.children = children_of(self.client, waiting)
        self.child_branches = [branch_of_task(self.client, c["task_id"]) for c in self.children]

    def conflict(self, child: int, *paths: str) -> None:
        self.git.conflicts[self.tips[child]] = list(paths)

    def release(self) -> None:
        """Let the Combine step begin, unless it was let already."""
        if self.held:
            self.held = False
            self.host.end(self.task_id)

    def settled(self, state: str) -> dict:
        self.release()
        return settle(self.client, self.id, state)

    def failed(self) -> dict:
        """The Combine step once the Run has failed, its branch being as it was before the step."""
        combine = step_of(self.settled("failed"), "combine")
        assert combine["state"] == "failed"
        assert self.git.branches[self.git.worktrees[self.path.resolve()]] == self.start
        assert self.git.unfinished_work(str(self.path)) is None
        assert self.start in combine["failure_message"]
        return combine

    @property
    def run(self) -> dict:
        return get_run(self.client, self.id)

    @property
    def head(self) -> str:
        return self.git.head_of(self.path)

    def calls(self) -> list[dict]:
        """How the Agents that were to resolve a Conflict were called."""
        return stand_in_claude.calls(self.claude)[4:]


@pytest.fixture
def parent(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> Parent:
    return Parent(client, git, session_host, tmp_path, workflows, claude)


def test_an_agent_resolves_a_conflict_and_go_completes_the_step(
    client: TestClient, parent: Parent, push_sender: FakePushSender
) -> None:
    register(client)
    parent.begin(resolving("a.txt", "b/c.txt"), after=TELL)
    parent.conflict(1, "a.txt", "b/c.txt")

    at_gate = parent.settled("at_gate")

    combine = step_of(at_gate, "combine")
    assert (combine["state"], combine["output"]) == ("waiting", None)
    [attempt] = combine["attempts"]
    assert (attempt["state"], attempt["cost_usd"]) == ("succeeded", 0.0123)
    assert attempt["merge"] == {
        "child_branch": parent.child_branches[1],
        "branch": parent.branch,
        "files": ["a.txt", "b/c.txt"],
    }
    # One of its merges is the Agent's, with the branch as it was and the child's commit joined.
    [merge] = [c for c, said in parent.git.messages.items()]
    assert parent.git._joined[merge] == parent.tips[1]
    assert parent.git.commit_contains(
        str(parent.tmp_path), parent.git._parents[merge], parent.start
    )
    message = parent.git.messages[merge]
    for named in ("An Agent resolved", parent.branch, parent.child_branches[1], "a.txt", "b/c.txt"):
        assert named in message
    # The Gate is cdeck's own, and nothing has come after it.
    gate = at_gate["gate"]
    assert (gate["step_key"], gate["answers"]) == (GATE, ["go", "no"])
    assert [s["key"] for s in at_gate["steps"]][-2:] == ["combine", GATE]
    assert all(s["key"] != GATE for s in at_gate["outline"])
    for named in (parent.branch, parent.child_branches[1], "kept both sides of b/c.txt"):
        assert named in gate["message"]
    effects = {e["answer"]: e["effect"] for e in gate["effects"]}
    assert "carries on" in effects["go"] and parent.start[:8] in effects["no"]
    needing = client.get("/api/desk").json()["needs_you"]
    assert parent.id in [item.get("run_id") for item in needing]
    until(lambda: any(m["event"] == "gate" and m["run_id"] == parent.id for m in sent(push_sender)))

    assert answer(client, parent.id, "go", "fine by me").status_code == 200

    after = parent.run
    assert (after["state"], after["gate"]["step_key"]) == ("at_gate", "tell")
    assert step_of(after, GATE)["output"] == {"answer": "go", "note": "fine by me"}
    combine = step_of(after, "combine")
    assert combine["state"] == "succeeded"
    child = parent.children[1]
    assert combine["output"]["tip"] == parent.head
    assert combine["output"]["resolved"] == [
        {
            "index": 1,
            "task_id": child["task_id"],
            "task_number": child["task_number"],
            "run_id": child["id"],
            "issue_number": None,
            "title": child["task_title"],
            "child_branch": parent.child_branches[1],
            "branch": parent.branch,
            "files": ["a.txt", "b/c.txt"],
            "other_files": [],
            "merge_commit": merge,
        }
    ]
    assert after["gate"]["message"] == (
        f"{parent.head}\nT-{child['task_id']} {child['task_title']}: a.txt, b/c.txt"
    )
    assert after["reached_file_changing_step"] is True
    for tip in parent.tips:
        assert parent.git.commit_contains(str(parent.tmp_path), parent.head, tip)


def test_several_conflicts_get_an_attempt_each_and_one_gate(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(
        resolving("a.txt"),
        resolving("b.txt", write={"b.txt": "merged\n", "a.txt": "adapted\n", "new.txt": "x\n"}),
        resolve=RESOLVE.replace("{}", "{limits: {minutes: 7, usd: 2}, model: opus}"),
    )
    parent.conflict(1, "a.txt")
    parent.conflict(2, "b.txt")

    at_gate = parent.settled("at_gate")

    attempts = step_of(at_gate, "combine")["attempts"]
    assert [a["merge"]["files"] for a in attempts] == [["a.txt"], ["b.txt"]]
    assert [a["limits"] for a in attempts] == [{"minutes": 7, "usd": 2, "turns": None}] * 2
    assert {a["model"] for a in attempts} == {"opus"}
    assert len([s for s in at_gate["steps"] if s["key"].startswith("cdeck:")]) == 1
    for reason in ("kept both sides of a.txt", "kept both sides of b.txt"):
        assert reason in at_gate["gate"]["message"]

    go(client, at_gate)
    resolved = step_of(parent.settled("completed"), "combine")["output"]["resolved"]
    assert [(r["files"], r["other_files"]) for r in resolved] == [
        (["a.txt"], []),
        (["b.txt"], ["a.txt", "new.txt"]),
    ]
    assert parent.git._files[resolved[1]["merge_commit"]] == {
        "a.txt": b"adapted\n",
        "b.txt": b"merged\n",
        "new.txt": b"x\n",
    }


def test_with_no_conflict_there_is_no_attempt_and_no_gate(parent: Parent) -> None:
    parent.begin()

    done = parent.settled("completed")

    combine = step_of(done, "combine")
    assert (combine["attempts"], combine["output"]["resolved"]) == ([], [])
    assert combine["output"]["tip"] == parent.head
    assert [c["index"] for c in combine["output"]["combined"]] == [0, 1, 2]
    assert not [s for s in done["steps"] if s["key"].startswith("cdeck:")]
    assert parent.calls() == []
    assert done["reached_file_changing_step"] is False


def test_the_prompt_holds_the_tasks_as_their_runs_held_them(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(resolving("a.txt"))
    parent.conflict(1, "a.txt")
    for task_id in (parent.task_id, parent.children[0]["task_id"], parent.children[1]["task_id"]):
        changed = client.patch(f"/api/tasks/{task_id}", json={"title": "edited {{ since }}"})
        assert changed.status_code == 200

    parent.settled("at_gate")

    [call] = parent.calls()
    prompt = call["stdin"]
    assert Path(call["cwd"]) == parent.path
    assert "edited" not in prompt
    already, merged = prompt.split("# Being merged from")
    assert "the big one" in already and "First piece" in already
    assert "Do the first piece." in already and "Second piece" not in already
    assert "Second piece" in merged and "Do the second piece." in merged
    assert "Third piece" not in prompt
    assert already.count("built") == merged.count("built") == 1  # the summaries
    for named in (parent.branch, parent.child_branches[1], "- a.txt", "do not merge"):
        assert named in prompt


@pytest.mark.parametrize("held_by", ["cap", "ceiling", "plan_limit"])
def test_the_step_waits_its_turn_with_a_clean_worktree(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    parent: Parent,
    held_by: str,
) -> None:
    parent.begin(resolving("a.txt", hang=True))
    parent.conflict(1, "a.txt")
    runs = client.app.state.runs
    if held_by == "cap":
        runs._agent_step_limit = 0
    elif held_by == "ceiling":
        runs._agent_step_ceiling = 0
    else:
        hold(client, 80)
        reporting_session(client, session_host, parent.project, five=90)
    parent.release()

    until(lambda: (runs.look(), parent.run["queued_for"])[1] == held_by)

    for _ in range(3):
        runs.look()
    assert parent.git.unfinished_work(str(parent.path)) is None
    assert parent.git.commit_contains(str(parent.tmp_path), parent.head, parent.tips[0])
    assert (parent.run["state"], parent.calls()) == ("queued", [])

    runs._agent_step_limit, runs._agent_step_ceiling = 1, None
    hold(client, None)
    settle(client, parent.id, "running")
    # It holds the one place for steps that change files, until it is cancelled.
    other = make_task(client, parent.project["id"], "other")
    write_workflow(workflows, "build", LOOK.replace("    changes_files: false\n", ""))
    waiting = dispatched(client, other["id"], "build")
    assert (waiting["state"], waiting["queued_for"]) == ("queued", "cap")
    assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200


def test_an_older_queued_run_keeps_its_place_over_a_combine_step_and_the_other_way_round(
    client: TestClient, workflows: Path, parent: Parent
) -> None:
    parent.begin(resolving("a.txt"))
    parent.conflict(0, "a.txt")
    runs = client.app.state.runs
    runs._agent_step_limit = 0
    parent.release()
    until(lambda: (runs.look(), parent.run["queued_for"])[1] == "cap")
    other = make_task(client, parent.project["id"], "other")
    write_workflow(workflows, "build", LOOK.replace("    changes_files: false\n", ""))
    runs._agent_step_limit = 1

    # The place is free, but the Combine step of the older Run waits for it.
    assert dispatched(client, other["id"], "build")["state"] == "queued"

    settle(client, parent.id, "at_gate")


def test_a_conflicts_agent_waits_for_a_queued_run_of_higher_priority(
    client: TestClient, workflows: Path, tmp_path: Path, parent: Parent
) -> None:
    held = tmp_path / "high"  # the higher Run keeps the place until this is there
    higher = {
        "wait_for": str(held),
        "lines": [stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
    }
    parent.begin(higher, resolving("a.txt"))
    parent.conflict(0, "a.txt")
    ranked(client, parent.project["id"])
    write_workflow(
        workflows,
        "mend",
        LOOK.replace("    changes_files: false\n", ""),
        projects=parent.project["name"],
    )
    runs = client.app.state.runs
    runs._agent_step_limit = 0
    parent.release()
    until(lambda: (runs.look(), parent.run["queued_for"])[1] == "cap")
    high = dispatched(client, task_of_kind(client, parent.project["id"], "repair"), "mend")

    runs._agent_step_limit = 1
    runs.look()

    assert get_run(client, high["id"])["state"] == "running"
    assert (parent.run["state"], parent.run["queued_for"]) == ("queued", "cap")
    assert step_of(parent.run, "combine")["attempts"] == []

    held.touch()
    settle(client, parent.id, "at_gate")
    assert get_run(client, high["id"])["state"] == "completed"


def test_the_attempt_is_steered_logged_and_costed_like_an_agent_steps(
    client: TestClient, parent: Parent
) -> None:
    files = resolving("a.txt")
    lines = files.pop("lines")
    parent.begin({**files, "lines": lines[:1], "steering": [{"lines": lines[1:]}]})
    parent.conflict(1, "a.txt")
    parent.release()
    runs = client.app.state.runs

    def attempts() -> list[dict]:
        runs.look()
        return step_of(parent.run, "combine")["attempts"]

    until(lambda: any(a["can_steer"] for a in attempts()))
    [attempt] = attempts()
    assert attempt["limits"] == {"minutes": 30, "usd": 5.0, "turns": None}
    sent_ = steer_request(client, parent.id, "Prefer theirs.", attempt["id"])
    assert sent_.status_code == 200, sent_.text

    at_gate = parent.settled("at_gate")
    [attempt] = step_of(at_gate, "combine")["attempts"]
    assert attempt["steering"] == "delivered"
    log = client.get(f"/api/runs/{parent.id}/attempts/{attempt['id']}/log").json()["events"]
    assert "Prefer theirs." in [event.get("text") for event in log]


UNEXPLAINED = resolving("a.txt", write={"a.txt": "merged\n", "b.txt": "merged\n"})
CANNOT = resolving("a.txt", "b.txt", outcome="cannot_resolve")
REJECTED = {
    "type": "rate_limit_event",
    "rate_limit_info": {"status": "rejected", "resetsAt": 1785369600},
}


@pytest.mark.parametrize("resolved_before", [False, True])
@pytest.mark.parametrize(
    ("agent", "reason", "said"),
    [
        pytest.param(
            resolving("a.txt", "b.txt", write={"a.txt": "merged\n"}),
            "combine_conflict",
            "markers in: b.txt",
            id="markers",
        ),
        pytest.param(UNEXPLAINED, "combine_conflict", "resolved: b.txt", id="unexplained"),
        pytest.param(CANNOT, "combine_conflict", "contradict each other", id="cannot"),
        pytest.param(
            {"lines": [stand_in_claude.init(), stand_in_claude.result({"outcome": "resolved"})]},
            "output_not_matching_schema",
            "required",
            id="schema",
        ),
        pytest.param(
            resolving("a.txt", "b.txt", lines=[stand_in_claude.init()], hang=True),
            "time_limit",
            "ran out of time",
            id="time",
        ),
        pytest.param(
            {
                "write_files": {"a.txt": "half"},
                "lines": [
                    stand_in_claude.init(),
                    REJECTED,
                    stand_in_claude.result(is_error=True, subtype="success", result="limit"),
                ],
                "exit_code": 1,
            },
            "stopped_by_plan_limit",
            "Plan limit",
            id="plan",
        ),
        pytest.param(
            resolving(
                "a.txt",
                "b.txt",
                write={"a.txt": "x", "b.txt": "x", "sub/.claude/settings.json": "{}"},
            ),
            "nested_configuration_changed",
            "sub/.claude/settings.json",
            id="configuration",
        ),
    ],
)
def test_a_failed_attempt_names_its_reason_and_puts_the_branch_back(
    parent: Parent, agent: dict, reason: str, said: str, resolved_before: bool
) -> None:
    parent.begin(
        *([resolving("z.txt")] if resolved_before else []),
        agent,
        resolve=RESOLVE.replace("{}", "{limits: {minutes: 0.05}}"),
    )
    if resolved_before:
        parent.conflict(0, "z.txt")
    parent.conflict(1, "a.txt", "b.txt")

    combine = parent.failed()

    assert combine["failure_reason"] == reason, combine["failure_message"]
    assert said in combine["failure_message"]
    assert len(combine["attempts"]) == (2 if resolved_before else 1)
    assert combine["attempts"][-1]["state"] in ("failed", "stopped_by_plan_limit")
    assert combine["output"] is None


@pytest.mark.parametrize("resolved_before", [False, True])
def test_an_agent_that_moves_the_tasks_own_branch_fails_the_step_without_accept(
    client: TestClient, parent: Parent, tmp_path: Path, resolved_before: bool
) -> None:
    carry_on = tmp_path / "carry-on"
    parent.begin(
        *([resolving("z.txt")] if resolved_before else []),
        resolving("a.txt", linger_until=str(carry_on)),
    )
    if resolved_before:
        parent.conflict(0, "z.txt")
    parent.conflict(1, "a.txt")
    parent.release()
    runs = client.app.state.runs
    until(
        lambda: (
            runs.look(),
            (made := step_of(parent.run, "combine")["attempts"])
            and (made[-1]["merge"]["files"], made[-1]["state"]) == (["a.txt"], "running"),
        )[1]
    )
    parent.git.commit(parent.path)
    moved_to = parent.head
    carry_on.touch()

    combine = parent.failed()

    assert combine["failure_reason"] == "branch_moved"
    assert moved_to in combine["failure_message"]
    approved = client.get(f"/api/runs/{parent.id}/text").json()
    accepted = client.post(f"/api/runs/{parent.id}/accept", json={"approved": approved})
    assert accepted.json()["reason"] == "accept_not_offered"


def test_another_branch_that_changed_fails_the_step_and_accept_is_offered(
    client: TestClient, git: FakeGit, parent: Parent, tmp_path: Path
) -> None:
    carry_on = tmp_path / "carry-on"
    parent.begin(resolving("a.txt", linger_until=str(carry_on)))
    parent.conflict(1, "a.txt")
    parent.settled("running")
    until(lambda: (client.app.state.runs.look(), parent.calls())[1])
    git.move_tag(tmp_path)
    carry_on.touch()

    combine = parent.failed()

    assert (combine["failure_reason"], combine["can_accept"]) == ("refs_changed", True)
    assert (
        combine["ref_changes"][0]["ref"] == "refs/tags/v1"
    )  # Accept itself: test_combine_retry_accept


def at_the_gate(parent: Parent, *agents: dict) -> dict:
    parent.begin(resolving("a.txt"), *agents)
    parent.conflict(1, "a.txt")
    return parent.settled("at_gate")


def test_no_puts_the_branch_back_and_a_retry_begins_anew(
    client: TestClient, parent: Parent
) -> None:
    at_the_gate(parent, resolving("a.txt"))

    assert answer(client, parent.id, "no", "not like that").status_code == 200

    combine = parent.failed()
    assert combine["failure_reason"] == "combine_conflict"
    assert step_of(parent.run, GATE)["output"] == {"answer": "no", "note": "not like that"}

    assert retry_run(client, parent.id).status_code == 200
    again = settle(client, parent.id, "at_gate")
    assert again["gate"]["step_key"] == f"{GATE}:2"
    assert [a["number"] for a in step_of(again, "combine")["attempts"]] == [1, 2]
    go(client, again)
    assert parent.settled("completed")["state"] == "completed"


def test_cancel_at_the_gate_puts_the_branch_back(client: TestClient, parent: Parent) -> None:
    at_the_gate(parent)

    assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200

    cancelled = parent.run
    assert cancelled["state"] == "cancelled"
    assert [step_of(cancelled, key)["state"] for key in ("combine", GATE)] == ["cancelled"] * 2
    assert parent.head == parent.start
    assert parent.git.unfinished_work(str(parent.path)) is None


@pytest.mark.parametrize("ending", ["no", "cancel"])
@pytest.mark.parametrize("change", ["commit", "file", "other branch"])
def test_what_you_changed_at_the_gate_is_left_alone_and_the_run_says_so(
    client: TestClient, parent: Parent, ending: str, change: str
) -> None:
    at_the_gate(parent)
    if change == "commit":
        parent.git.commit(parent.path)
    elif change == "file":
        (parent.path / "mine.txt").write_text("mine")
    else:
        parent.git.switch_branch(parent.path, "mine")
    before = parent.git.branches_of(parent.tmp_path)

    if ending == "no":
        assert answer(client, parent.id, "no").status_code == 200
    else:
        assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200

    assert parent.git.branches_of(parent.tmp_path) == before
    assert (parent.path / "a.txt").read_text() == "merged\n"
    if change == "file":
        assert (parent.path / "mine.txt").read_text() == "mine"
    said = step_of(parent.run, "combine")["failure_message"]
    assert "left" in said and "alone" in said and parent.start in said


def test_go_takes_the_branch_as_it_stands_with_your_commit(
    client: TestClient, parent: Parent
) -> None:
    at_the_gate(parent)
    parent.git.commit(parent.path)

    go(client, parent.run)

    output = step_of(parent.settled("completed"), "combine")["output"]
    assert output["tip"] == parent.head != output["resolved"][0]["merge_commit"]


def test_a_put_back_that_fails_is_the_reason_of_the_step(
    client: TestClient, parent: Parent
) -> None:
    at_the_gate(parent)
    parent.git.put_back_fails = True

    assert answer(client, parent.id, "no").status_code == 200

    combine = step_of(parent.run, "combine")
    assert combine["failure_reason"] == "branch_not_restored"
    assert parent.start in combine["failure_message"]


def test_a_cancel_while_the_step_waits_its_turn_puts_the_branch_back(
    client: TestClient, parent: Parent
) -> None:
    parent.begin()
    parent.conflict(2, "a.txt")
    client.app.state.runs._agent_step_limit = 0
    parent.release()
    until(lambda: (client.app.state.runs.look(), parent.run["queued_for"])[1] == "cap")
    assert parent.head != parent.start  # two children merged without an Agent

    assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200

    assert parent.head == parent.start


def test_what_you_commit_while_the_step_waits_its_turn_is_not_lost(
    client: TestClient, session_host: FakeSessionHost, parent: Parent
) -> None:
    parent.begin(resolving("a.txt"))
    parent.conflict(2, "a.txt")
    client.app.state.runs._agent_step_limit = 0
    parent.release()
    until(lambda: (client.app.state.runs.look(), parent.run["queued_for"])[1] == "cap")
    parent.git.commit(parent.path)
    mine = parent.head
    client.app.state.runs._agent_step_limit = 1

    settle(client, parent.id, "at_gate")  # goes on above the commit, which is not merged again

    assert parent.git.commit_contains(str(parent.tmp_path), parent.head, mine)


def test_the_task_reaching_done_at_the_gate_leaves_the_branch_and_says_where_it_was(
    client: TestClient, parent: Parent
) -> None:
    at_the_gate(parent)
    resolved = parent.head

    for task_id in (*(c["task_id"] for c in parent.children), parent.task_id):
        moved(client, task_id, "done")

    assert parent.run["state"] == "cancelled"
    assert parent.start in step_of(parent.run, "combine")["failure_message"]
    assert parent.git.branches_of(parent.tmp_path)[parent.branch] == resolved


def test_the_end_commit_of_each_child_is_listed_as_ever(client: TestClient, parent: Parent) -> None:
    at_the_gate(parent)
    go(client, parent.run)
    combined = step_of(parent.settled("completed"), "combine")["output"]["combined"]
    assert [c["commit"] for c in combined] == [end_commit_of(client, c["run_id"]) for c in combined]
