# ruff: noqa: F811  (the `clock` fixture is imported, and the tests take it by name)
"""A Merge step with `resolve:` resolves its Conflict with the default branch (ADR-0068): through
the HTTP API with the fake GitHub, the stand-in Agent and a clock the test moves, against real git
and a real `origin`. The Project's files are in no folders this repository has.
"""

import time
from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from git_repository import GitRepositories
from git_repository import git as run_git
from run_helpers import dispatched, get_run, retry_run
from sqlmodel import Session, col, select
from test_combine_steps import step_of
from test_gate_steps import answer
from test_join_steps import settle
from test_merge_steps import kinds, task_of
from test_merge_waiting import Clock, app_clock, clock  # noqa: F401
from test_post_step_checks import accept
from test_projects import make_project
from test_run_notifications import sent
from test_run_restarts import restarted
from test_sync import REPO
from test_tasks import make_task
from test_web_push import register
from track_helpers import lanes, no_longer
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.board.models import Task
from cdeck.git import GitCli
from cdeck.github import Checks, FailedCheck
from cdeck.workflows import records
from cdeck.workflows.models import Attempt

pytestmark = [
    pytest.mark.heavy,
    pytest.mark.parallel_sessions(),
    pytest.mark.usefixtures("tracks_may_merge"),
]

VERIFIED = """\
    resolve:
      verify:
        commands:
          - run: grep -q both a.txt
"""
ENDED = ("completed", "failed", "cancelled")


def flow(block: str) -> str:
    return f"""\
version: 1
projects: [alpha]
steps:
  - id: build
    type: agent
    prompt: Build it.
  - id: ask
    type: gate
    message: Merge it?
    answers: [go]
  - id: merge
    type: merge
{block}"""


def plays(output: dict | None = None, **scenario) -> dict:
    return {"lines": [stand_in_claude.init(), stand_in_claude.result(output)], **scenario}


def builds(files: dict[str, str]) -> dict:
    return plays(commit=files)


def resolves(*paths: str, text: str = "both\n", write: dict | None = None, **more) -> dict:
    paths = paths or ("a.txt",)
    given = {
        "outcome": "resolved",
        "files": [{"path": path, "reason": f"kept both sides of {path}"} for path in paths],
        "reason": "",
    }
    return plays(given, write_files={p: text for p in paths} if write is None else write, **more)


def cannot(reason: str = "The two sides contradict each other.") -> dict:
    return plays({"outcome": "cannot_resolve", "files": [], "reason": reason})


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def git(tmp_path: Path) -> GitCli:
    return GitCli(tmp_path / "data" / "worktrees")


def commit_files(checkout: Path, files: dict[str, str], message: str) -> None:
    for name, text in files.items():
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        (checkout / name).write_text(text)
        run_git(checkout, "add", "--force", "--", name)
    run_git(checkout, "commit", "--quiet", "-m", message)


class Resolving:
    """A Task whose Run is At a Gate before its Merge step, in a repository with an `origin`."""

    def __init__(self, client, github, session_host, tmp_path, workflows, claude, clock) -> None:
        self.client, self.github, self.host = client, github, session_host
        self.tmp_path, self.workflows, self.claude, self.clock = tmp_path, workflows, claude, clock
        self.repository = tmp_path / "shop"
        self.origin = tmp_path / "origin.git"

    def begin(
        self,
        block: str = VERIFIED,
        *resolving: dict,
        build: dict[str, str] | None = None,
        base: dict[str, str] | None = None,
        **project,
    ) -> "Resolving":
        GitRepositories().make_repository(self.repository)
        self.origin.mkdir()
        run_git(self.origin, "init", "--bare", "--quiet", "--initial-branch=main")
        run_git(self.repository, "remote", "add", "origin", str(self.origin))
        run_git(self.repository, "tag", "moved")  # for a test to move, which fails a step
        commit_files(self.repository, base or {"base.txt": "base\n"}, "base")
        run_git(self.repository, "push", "--quiet", "origin", "main")
        run_git(self.repository, "remote", "set-head", "origin", "main")
        found = make_project(self.client, self.repository, name="alpha")
        self.github.add_repo(REPO)
        settings = {"parallel_sessions": True, "github_repo": REPO, "merge_without_you": True}
        self.project = updated(self.client, found["id"], **{**settings, **project})
        write_workflow(self.workflows, "flow", flow(block))
        self.plays = [builds(build or {"a.txt": "ours\n"}), *resolving]
        stand_in_claude.script(self.claude, sequence=self.plays)
        self.task = make_task(self.client, self.project["id"], "the work")
        self.run = dispatched(self.client, self.task["id"], "flow")
        settle(self.client, self.run["id"], "at_gate")
        return self

    # --- the branches ----------------------------------------------------------------------

    def land(self, files: dict[str, str]) -> str:
        """Commit the files on the default branch of `origin`, as a merge made on GitHub does:
        from another clone, so that no branch of the Project's repository moves.
        """
        other = self.tmp_path / "elsewhere"
        if not other.is_dir():
            run_git(self.tmp_path, "clone", "--quiet", str(self.origin), str(other))
        run_git(other, "pull", "--quiet", "origin", "main")
        commit_files(other, files, "theirs")
        run_git(other, "push", "--quiet", "origin", "main")
        return run_git(other, "rev-parse", "HEAD")

    @property
    def branch(self) -> str:
        return task_of(self.client, self.task)["worktree_branch"]

    @property
    def worktree(self) -> Path:
        return Path(task_of(self.client, self.task)["worktree_path"])

    @property
    def head(self) -> str:
        return run_git(self.repository, "rev-parse", f"refs/heads/{self.branch}")

    @property
    def pushed(self) -> str | None:
        """Where the branch is on `origin`, None if it was never pushed."""
        listed = run_git(self.origin, "for-each-ref", "--format=%(objectname)", "refs/heads/T-*/**")
        return listed or None

    def parents(self, commit: str) -> list[str]:
        return run_git(self.repository, "rev-list", "--parents", "-n1", commit).split()[1:]

    def held(self, commit: str, path: str) -> str:
        return run_git(self.repository, "show", f"{commit}:{path}")

    def clean(self) -> bool:
        return run_git(self.worktree, "status", "--porcelain", "--untracked-files=all") == ""

    # --- the Run ---------------------------------------------------------------------------

    def go(self) -> "Resolving":
        assert answer(self.client, self.run["id"], "go").status_code == 200
        return self

    def look(self) -> dict:
        self.client.app.state.runs.look()
        return get_run(self.client, self.run["id"])

    def until(self, check: Callable[[dict], object]) -> dict:
        """Look at the Runs until the check holds of the Merge step, or the Run has ended."""
        deadline = time.monotonic() + 60
        while True:
            run = self.look()
            if check(step_of(run, "merge")) or run["state"] in ENDED:
                return run
            assert time.monotonic() < deadline, f"It did not happen: {step_of(run, 'merge')}"
            time.sleep(0.05)

    def ended(self) -> dict:
        return self.until(lambda step: False)

    def waiting_for_checks(self) -> dict:
        """The Merge step, once it has pushed and waits for the checks of that commit."""
        run = self.until(lambda step: step["checks_wait_started_at"])
        step = step_of(run, "merge")
        assert step["state"] == "running", step
        return step

    def checks(self, checks: Checks | None = None) -> dict:
        """Have GitHub show the Pull request at the pushed commit, with these checks (none by
        default), and let the time for one to appear pass. The Run as it ends.
        """
        step = self.waiting_for_checks()
        url, head = step["output"]["pull_request"], step["output"]["head"]
        number = int(url.rsplit("/", 1)[1])
        self.github.open_pull_request_on(REPO, self.branch, number, head=head)
        if checks is not None:
            self.github.set_checks(REPO, head, checks)
        self.clock.advance(seconds=61)
        return self.ended()

    def merge(self, run: dict | None = None) -> dict:
        return step_of(run or get_run(self.client, self.run["id"]), "merge")


@pytest.fixture
def scene(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    clock: Clock,
) -> Resolving:
    return Resolving(client, github, session_host, tmp_path, workflows, claude, clock)


def wait_until(condition: Callable[[], object]) -> None:
    deadline = time.monotonic() + 60
    while not condition():
        assert time.monotonic() < deadline, "It did not happen."
        time.sleep(0.02)


def wait_for_calls(claude: Path, count: int) -> None:
    wait_until(lambda: len(stand_in_claude.calls(claude)) >= count)


def merged_head(scene: Resolving) -> str:
    [head] = [write[4] for write in scene.github.writes if write[0] == "merge"]
    return head


# --- a Conflict resolved, tested and merged ---------------------------------------------------


def test_a_conflict_found_as_the_step_begins_is_resolved_verified_and_merged(
    scene: Resolving, claude: Path
) -> None:
    scene.begin(VERIFIED, resolves())
    ours, branch = scene.head, scene.branch
    theirs = scene.land({"a.txt": "theirs\n"})

    assert answer(scene.client, scene.run["id"], "go", "Keep both lines.").status_code == 200
    done = scene.checks()

    assert done["state"] == "completed", done
    step = scene.merge(done)
    head = step["output"]["head"]
    assert head == merged_head(scene) == scene.pushed
    assert scene.parents(head) == [ours, theirs]
    assert scene.held(head, "a.txt") == "both"
    [resolved] = step["output"]["resolved"]
    assert resolved == {
        "files": ["a.txt"],
        "other_files": [],
        "merge_commit": head,
        "tested": "verify",
    }
    [attempt] = step["attempts"]
    assert attempt["state"] == "succeeded"
    assert attempt["verification"]["passed"] is True
    assert attempt["merge"] == {"child_branch": "main", "branch": branch, "files": ["a.txt"]}
    [shown] = step["resolutions"]["resolutions"]
    assert [(f["path"], f["reason"]) for f in shown["files"]] == [
        ("a.txt", "kept both sides of a.txt")
    ]
    prompt = str(stand_in_claude.calls(claude)[1]["stdin"])
    for told in ("A merge met a conflict", "`main`", branch, "a.txt", "the work"):
        assert told in prompt, told
    assert "What the user said during this Run" in prompt
    assert "Note at Gate ask (go): Keep both lines." in prompt
    assert "asking" not in prompt
    assert task_of(scene.client, scene.task)["column"] == "done"


def says(verified: str) -> dict:
    return {"outcome": verified, "summary": "Saw to it.", "questions": ""}


def fixes(files: dict[str, str] | None = None, outcome: str = "fixed", **more) -> dict:
    """A Verify round's Agent, which commits these files."""
    return plays(says(outcome), **({"commit": files} if files else {}), **more)


def failed(scene: Resolving, run: dict, reason: str = "merge_conflict") -> dict:
    """The Merge step, which Failed for this reason and merged nothing."""
    step = scene.merge(run)
    assert (run["state"], step["state"], step["failure_reason"]) == ("failed", "failed", reason), (
        step
    )
    assert "merge" not in kinds(scene.github)
    return step


def skipped_untested(scene: Resolving, run: dict) -> dict:
    """The step is Skipped, as nothing tested the Resolution: pushed, kept and not merged."""
    step = scene.merge(run)
    assert step["state"] == "skipped", step
    assert "Nothing tested" in step["skip_reason"]
    assert step["output"]["head"] == scene.head == scene.pushed
    [resolved] = step["output"]["resolved"]
    assert (resolved["merge_commit"], resolved["tested"]) == (scene.head, None)
    assert "merge" not in kinds(scene.github)
    assert task_of(scene.client, scene.task)["column"] != "done"
    return step


def put_back(scene: Resolving, to: str) -> None:
    assert scene.head == to
    assert scene.clean(), run_git(scene.worktree, "status")
    assert not (scene.worktree / ".git").is_dir()
    assert scene.pushed is None


def conflicting(scene: Resolving, block: str = VERIFIED, *resolving: dict, **more) -> str:
    """Begin, and have the default branch conflict with the Task's branch: whose commit is that."""
    scene.begin(block, *resolving, **more)
    ours = scene.head
    scene.land({"a.txt": "theirs\n"})
    return ours


# --- tested, or not ---------------------------------------------------------------------------

UNVERIFIED = "    resolve: {}\n"


def test_a_passed_github_check_on_the_resolutions_commit_lets_it_merge(scene: Resolving) -> None:
    conflicting(scene, UNVERIFIED, resolves())

    done = scene.go().checks(Checks("passed"))

    assert done["state"] == "completed", done
    [resolved] = scene.merge(done)["output"]["resolved"]
    assert (resolved["merge_commit"], resolved["tested"]) == (merged_head(scene), "checks")


def test_checks_that_were_all_skipped_or_neutral_test_nothing(scene: Resolving) -> None:
    conflicting(scene, UNVERIFIED, resolves())

    done = scene.go().checks(Checks("passed", none_succeeded=True))

    assert done["state"] == "completed", done
    skipped_untested(scene, done)


def test_where_no_check_appears_and_nothing_is_verified_the_step_is_skipped(
    scene: Resolving,
) -> None:
    conflicting(scene, UNVERIFIED, resolves())

    done = scene.go().checks()

    assert done["state"] == "completed", done
    skipped_untested(scene, done)


def test_with_wait_for_checks_off_an_unverified_resolution_is_not_merged(
    scene: Resolving,
) -> None:
    conflicting(scene, UNVERIFIED, resolves(), wait_for_checks=False)

    done = scene.go().ended()

    skipped_untested(scene, done)


def test_a_failed_check_on_the_resolution_leaves_what_was_pushed(scene: Resolving) -> None:
    conflicting(scene, VERIFIED, resolves())

    done = scene.go().checks(Checks("failed", (FailedCheck("ci", None, None),)))

    step = failed(scene, done, "merge_check_failed")
    assert scene.head == scene.pushed == step["output"]["head"]
    assert scene.held(scene.head, "a.txt") == "both"


def test_with_fix_checks_a_fix_on_top_of_a_resolution_is_tested_by_its_own_checks(
    scene: Resolving,
) -> None:
    fix = {"outcome": "fixed", "summary": "Fixed.", "reason": "", "questions": ""}
    conflicting(
        scene,
        "    resolve: {}\n    fix_checks: {}\n",
        resolves(),
        plays(fix, commit={"fixed.txt": "yes\n"}),
    )
    scene.go()
    step = scene.waiting_for_checks()
    resolution = step["output"]["head"]
    number = int(step["output"]["pull_request"].rsplit("/", 1)[1])
    scene.github.open_pull_request_on(REPO, scene.branch, number, head=resolution)
    scene.github.set_checks(REPO, resolution, Checks("failed", (FailedCheck("ci", None, None),)))
    scene.clock.advance(seconds=61)
    scene.until(lambda s: (s["output"] or {}).get("head") not in (None, resolution))

    done = scene.checks(Checks("passed"))

    assert done["state"] == "completed", done
    step = scene.merge(done)
    assert scene.parents(merged_head(scene)) == [resolution]
    assert [r["merge_commit"] for r in step["output"]["resolved"]] == [resolution]
    assert len(step["output"]["fixes"]) == 1
    assert len(step["attempts"]) == 2


# --- where a round begins ---------------------------------------------------------------------


def test_a_conflict_found_just_before_merging_begins_a_round(scene: Resolving) -> None:
    scene.begin(VERIFIED, resolves())
    ours = scene.head
    scene.go()
    first = scene.waiting_for_checks()
    assert first["output"]["resolved"] == []
    number = int(first["output"]["pull_request"].rsplit("/", 1)[1])
    scene.github.open_pull_request_on(REPO, scene.branch, number, head=ours)
    theirs = scene.land({"a.txt": "theirs\n"})
    scene.clock.advance(seconds=61)
    scene.until(lambda s: s["output"].get("resolved") and s["checks_wait_started_at"])

    done = scene.checks()

    assert done["state"] == "completed", done
    assert scene.parents(merged_head(scene)) == [ours, theirs]


def test_the_agent_is_told_of_the_tasks_merged_into_the_default_branch_meanwhile(
    scene: Resolving, claude: Path
) -> None:
    scene.begin(VERIFIED, resolves())
    before = scene.head
    theirs = scene.land({"a.txt": "theirs\n"})
    for title, commit in (("The rival work", theirs), ("Long ago", before)):
        task = make_task(scene.client, scene.project["id"], title)
        with Session(scene.client.app.state.engine) as db:
            stored = db.get(Task, task["id"])
            stored.merge_commit = commit
            db.add(stored)
            db.commit()

    done = scene.go().checks()

    assert done["state"] == "completed", done
    prompt = str(stand_in_claude.calls(claude)[1]["stdin"])
    assert "The rival work" in prompt
    assert "Long ago" not in prompt  # its merge the Task's branch held already
    [shown] = scene.merge(done)["resolutions"]["resolutions"]
    assert [child["title"] for child in shown["merged"]["children"]] == ["The rival work"]


def test_a_default_branch_that_moved_without_a_conflict_begins_no_round(
    scene: Resolving,
) -> None:
    scene.begin(VERIFIED, resolves())
    ours = scene.head
    scene.land({"other.txt": "theirs\n"})

    done = scene.go().checks()

    step = scene.merge(done)
    assert step["state"] == "succeeded", step
    assert (merged_head(scene), step["output"]["resolved"], step["attempts"]) == (ours, [], [])


def test_a_conflict_that_git_then_merges_cleanly_uses_up_no_round(
    scene: Resolving, git: GitCli, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene.begin(VERIFIED)
    ours = scene.head
    scene.land({"other.txt": "theirs\n"})
    conflicts = git.default_branch_conflicts
    said: list[bool] = []

    def once(worktree: str, branch: str) -> list[str]:
        if not said:
            said.append(True)
            return ["a.txt"]
        return conflicts(worktree, branch)

    monkeypatch.setattr(git, "default_branch_conflicts", once)

    done = scene.go().checks()

    step = scene.merge(done)
    assert step["state"] == "succeeded", step
    assert (merged_head(scene), step["output"]["resolved"], step["attempts"]) == (ours, [], [])


def test_a_conflict_reported_again_where_git_merges_cleanly_fails_the_step(
    scene: Resolving, git: GitCli, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene.begin(VERIFIED)
    ours = scene.head
    scene.land({"other.txt": "theirs\n"})
    monkeypatch.setattr(git, "default_branch_conflicts", lambda worktree, branch: ["a.txt"])

    done = scene.go().ended()

    step = failed(scene, done)
    assert "merges them cleanly" in step["failure_message"]
    put_back(scene, ours)


def test_a_later_step_reads_the_resolved_files(
    scene: Resolving, push_sender: FakePushSender
) -> None:
    register(scene.client)
    block = VERIFIED + (
        '  - id: say\n    type: notify\n    message: "Resolved {{ merge.resolved }}"\n'
    )
    conflicting(scene, block, resolves())

    done = scene.go().checks()

    assert done["state"] == "completed", done
    wait_until(lambda: any("Resolved a.txt" in n.get("body", "") for n in sent(push_sender)))


def test_a_step_without_the_block_fails_at_a_conflict_as_before(scene: Resolving) -> None:
    ours = conflicting(scene, "")

    done = scene.go().ended()

    step = failed(scene, done)
    assert step["attempts"] == []
    assert "a.txt" in step["failure_message"]
    put_back(scene, ours)


def during_first_round(scene: Resolving, rounds: int, *second: dict) -> str:
    """A second Conflict lands while the first round's Agent is at work. Returns the Task's own
    commit.
    """
    held = scene.tmp_path / "held"
    ours = conflicting(
        scene,
        f"    resolve:\n      rounds: {rounds}\n      verify:\n        commands:\n"
        "          - run: grep -q both a.txt\n",
        resolves(wait_for=str(held)),
        *second,
    )
    scene.go()
    scene.until(lambda s: s["attempts"])
    wait_for_calls(scene.claude, 2)
    scene.land({"a.txt": "theirs again\n"})
    held.touch()
    return ours


def test_a_new_conflict_meanwhile_is_resolved_in_a_second_round(scene: Resolving) -> None:
    ours = during_first_round(scene, 2, resolves(text="both again\n"))

    done = scene.checks()

    assert done["state"] == "completed", done
    step = scene.merge(done)
    first, second = step["output"]["resolved"]
    assert [first["tested"], second["tested"]] == ["verify", "verify"]
    assert scene.parents(second["merge_commit"])[0] == first["merge_commit"]
    assert scene.parents(first["merge_commit"])[0] == ours
    assert merged_head(scene) == second["merge_commit"]
    assert len(step["resolutions"]["resolutions"]) == 2


def test_a_second_round_that_fails_puts_back_the_first_resolution_too(scene: Resolving) -> None:
    ours = during_first_round(scene, 2, cannot("The sides disagree."))

    done = scene.ended()

    step = failed(scene, done)
    assert "The sides disagree." in step["failure_message"]
    assert len(step["attempts"]) == 2
    put_back(scene, ours)


def test_rounds_spent_fail_the_step_and_put_the_branch_back(scene: Resolving) -> None:
    ours = during_first_round(scene, 1)

    done = scene.ended()

    step = failed(scene, done)
    assert "1 round" in step["failure_message"]
    assert len(step["attempts"]) == 1
    put_back(scene, ours)


# --- what can't be resolved -------------------------------------------------------------------


def test_a_conflict_the_agent_cannot_resolve_fails_with_its_reason_and_is_put_back(
    scene: Resolving, push_sender: FakePushSender
) -> None:
    register(scene.client)
    ours = conflicting(scene, VERIFIED, cannot("They want the opposite."))

    done = scene.go().ended()

    step = failed(scene, done)
    assert "They want the opposite." in step["failure_message"]
    wait_until(
        lambda: any("They want the opposite." in n.get("body", "") for n in sent(push_sender))
    )
    put_back(scene, ours)


def test_verify_commands_that_fail_are_fixed_by_a_verify_round(scene: Resolving) -> None:
    conflicting(scene, VERIFIED, resolves(text="one\n"), fixes({"a.txt": "both\n"}))

    done = scene.go().checks()

    assert done["state"] == "completed", done
    step = scene.merge(done)
    [resolved] = step["output"]["resolved"]
    assert resolved["tested"] == "verify"
    assert scene.parents(merged_head(scene)) == [resolved["merge_commit"]]
    assert [a["state"] for a in step["attempts"]] == ["failed", "succeeded"]


@pytest.mark.parametrize("round_", [fixes(outcome="cannot_fix"), fixes({"b.txt": "no\n"}), fixes()])
def test_verify_commands_no_round_fixes_fail_with_merge_conflict_and_all_is_put_back(
    scene: Resolving, round_: dict
) -> None:
    block = """\
    resolve:
      verify:
        rounds: 1
        commands:
          - run: touch left.txt && grep -q both a.txt
"""
    ours = conflicting(scene, block, resolves(text="one\n"), round_)

    done = scene.go().ended()

    step = failed(scene, done)
    assert "grep -q both a.txt" in step["failure_message"]
    put_back(scene, ours)
    assert not (scene.worktree / "left.txt").exists()


def commit_in_worktree(scene: Resolving, files: dict[str, str]) -> str:
    """A commit of the user's on the Task's branch: where the branch is after it."""
    commit_files(scene.worktree, files, "mine")
    return scene.head


@pytest.mark.parametrize(
    "path", [".claude/settings.json", "web/.codex/config.toml", ".mcp.json", ".github/ci.yml"]
)
def test_a_conflict_in_a_file_only_you_may_resolve_starts_no_agent(
    scene: Resolving, claude: Path, path: str
) -> None:
    scene.begin(VERIFIED)
    ours = commit_in_worktree(scene, {path: "ours\n"})
    scene.land({path: "theirs\n"})

    done = scene.go().ended()

    step = failed(scene, done)
    assert step["attempts"] == []
    assert f"no Agent may write: {path}" in step["failure_message"]
    assert len(stand_in_claude.calls(claude)) == 1
    put_back(scene, ours)


def test_such_files_that_come_in_cleanly_from_the_default_branch_are_merged(
    scene: Resolving,
) -> None:
    scene.begin(VERIFIED, resolves())
    scene.land({"a.txt": "theirs\n", ".github/ci.yml": "on\n", ".claude/x.json": "{}\n"})

    done = scene.go().checks()

    assert done["state"] == "completed", done
    assert scene.held(merged_head(scene), ".github/ci.yml") == "on"


# --- Cancel and a restart of cdeck --------------------------------------------------------------


def held_at(scene: Resolving, phase: str) -> tuple[str, Path]:
    """The Run brought to a phase of its round, where it stays until the file is made: the
    resolving Attempt at work, its Verify commands running, or the round waiting for a place.
    Also the Task's own commit.
    """
    release = scene.tmp_path / "release"
    command = f"touch left.txt; while [ ! -e {release} ]; do sleep 0.02; done; rm left.txt"
    block = VERIFIED
    if phase == "verify":
        block = f"    resolve:\n      verify:\n        commands:\n          - run: '{command}'\n"
    agent = resolves(wait_for=str(release)) if phase == "attempt" else resolves()
    ours = conflicting(scene, block, agent)
    if phase == "waiting":
        scene.host.open(scene.task["id"])
    scene.go()
    if phase == "waiting":
        wait_until(lambda: scene.look()["state"] == "queued")
    elif phase == "attempt":
        scene.until(lambda s: s["attempts"])
        wait_for_calls(scene.claude, 2)
    else:
        scene.until(lambda s: (scene.worktree / "left.txt").exists())
    return ours, release


PHASES = ("attempt", "verify", "waiting")


@pytest.mark.parametrize("phase", PHASES)
def test_cancel_during_a_round_puts_the_branch_back(scene: Resolving, phase: str) -> None:
    ours, _ = held_at(scene, phase)

    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200

    def is_back() -> bool:
        scene.look()
        return scene.head == ours and scene.clean()

    wait_until(is_back)
    assert scene.look()["state"] == "cancelled"
    put_back(scene, ours)


@pytest.mark.parametrize("phase", PHASES)
def test_a_restart_during_a_round_finishes_it(
    scene: Resolving,
    phase: str,
    tmp_path: Path,
    database_file: Path,
    git: GitCli,
    push_sender: FakePushSender,
) -> None:
    ours, release = held_at(scene, phase)
    first = scene.client

    with restarted(tmp_path, database_file, scene.github, git, push_sender, scene.clock) as again:
        scene.client = again
        release.touch()
        done = scene.checks()
        scene.client = first

    assert done["state"] == "completed", done
    assert scene.parents(merged_head(scene))[0] == ours


# --- your own commits -----------------------------------------------------------------------------


@pytest.mark.parametrize("phase", ["waiting", "verify"])
def test_a_commit_of_yours_during_a_round_is_never_dropped(scene: Resolving, phase: str) -> None:
    _, release = held_at(scene, phase)
    mine = commit_in_worktree(scene, {"mine.txt": "mine\n"})
    release.touch()
    scene.host.end(scene.task["id"]) if phase == "waiting" else None

    done = scene.ended()

    assert done["state"] == "failed", done
    assert scene.merge(done)["failure_reason"] == "merge_branch_moved"
    assert run_git(scene.repository, "merge-base", "--is-ancestor", mine, scene.head) == ""
    assert scene.pushed is None


def test_a_commit_of_yours_after_the_resolution_is_neither_merged_nor_dropped(
    scene: Resolving,
) -> None:
    conflicting(scene, VERIFIED, resolves())
    scene.go()
    scene.until(
        lambda s: (
            [r for r in s["output"].get("resolved", []) if r["tested"]] if s["output"] else False
        )
    )
    mine = commit_in_worktree(scene, {"mine.txt": "mine\n"})

    done = scene.ended()

    step = failed(scene, done, "merge_branch_moved")
    assert "left" in step["failure_message"]
    assert scene.head == mine
    assert scene.pushed is None


def test_cancel_after_a_commit_of_yours_while_a_round_waits_leaves_it(scene: Resolving) -> None:
    held_at(scene, "waiting")
    mine = commit_in_worktree(scene, {"mine.txt": "mine\n"})

    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200

    scene.look()
    assert scene.head == mine


def test_a_merge_under_way_as_cdeck_stopped_is_taken_back_as_the_step_is_skipped(
    scene: Resolving, git: GitCli, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = conflicting(scene, VERIFIED, resolves())
    stopped = stops_as_it_merges(git, monkeypatch)
    scene.go()
    scene.until(lambda s: stopped)
    assert not scene.clean()

    updated(scene.client, scene.project["id"], merge_without_you=False)
    done = scene.ended()

    assert scene.merge(done)["state"] == "skipped", scene.merge(done)
    assert run_git(scene.worktree, "ls-files", "--unmerged") == ""
    put_back(scene, ours)


def test_cancel_after_a_merge_under_way_as_cdeck_stopped_leaves_nothing_of_it(
    scene: Resolving, git: GitCli, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = conflicting(scene, VERIFIED, resolves())
    stopped = stops_as_it_merges(git, monkeypatch)
    scene.go()
    scene.until(lambda s: stopped)

    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200

    scene.look()
    put_back(scene, ours)


def stops_as_it_merges(git: GitCli, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Have cdeck stop once git left the merge open, before it records that. The list is filled
    when it has.
    """
    opened, stopped = git.leave_conflict_open, []

    def stops(worktree: str, commit: str) -> None:
        opened(worktree, commit)
        monkeypatch.setattr(git, "leave_conflict_open", opened)
        stopped.append(True)
        raise RuntimeError("cdeck stopped")

    monkeypatch.setattr(git, "leave_conflict_open", stops)
    return stopped


# --- files of yours while a Verify round waits -----------------------------------------------


def a_verify_round_waiting(scene: Resolving) -> str:
    """The Verify commands failed, leaving `left.txt`, and the round waits for a Session to end.
    The Task's own commit.
    """
    held = scene.tmp_path / "held"
    block = """\
    resolve:
      verify:
        commands:
          - run: touch left.txt && grep -q both a.txt
"""
    ours = conflicting(scene, block, resolves(text="one\n", wait_for=str(held)), fixes())
    scene.go()
    scene.until(lambda s: s["attempts"])
    wait_for_calls(scene.claude, 2)
    scene.host.open(scene.task["id"])
    held.touch()
    wait_until(lambda: scene.look()["state"] == "queued")
    assert (scene.worktree / "left.txt").exists()
    return ours


def test_cancel_while_a_verify_round_waits_drops_what_the_commands_left(
    scene: Resolving,
) -> None:
    ours = a_verify_round_waiting(scene)

    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200

    scene.look()
    put_back(scene, ours)
    assert not (scene.worktree / "left.txt").exists()


@pytest.mark.parametrize("edited", ["base.txt", "left.txt", "new.txt"])
def test_cancel_while_a_verify_round_waits_keeps_what_you_edited(
    scene: Resolving, edited: str
) -> None:
    a_verify_round_waiting(scene)
    head = scene.head
    (scene.worktree / edited).write_text("mine\n")

    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200

    scene.look()
    assert scene.head == head
    assert (scene.worktree / edited).read_text() == "mine\n"


def test_a_verify_round_does_not_start_on_files_you_edited(scene: Resolving, claude: Path) -> None:
    a_verify_round_waiting(scene)
    (scene.worktree / "base.txt").write_text("mine\n")
    scene.host.end(scene.task["id"])

    done = scene.ended()

    step = failed(scene, done, "merge_worktree_dirty")
    assert "changed since" in step["failure_message"]
    assert (scene.worktree / "base.txt").read_text() == "mine\n"
    assert len(stand_in_claude.calls(claude)) == 2


# --- once pushed, nothing is put back ---------------------------------------------------------


@pytest.mark.parametrize("fails", ["push", "pull_request"])
def test_a_push_or_pull_request_that_fails_keeps_the_tested_resolution(
    scene: Resolving, fails: str
) -> None:
    ours = conflicting(scene, VERIFIED, resolves())
    if fails == "push":
        hook = scene.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
    else:
        scene.github.pull_request_failure = "GitHub is down."

    done = scene.go().ended()

    step = scene.merge(done)
    assert done["state"] == "failed", done
    assert step["failure_reason"] in ("merge_push_failed", "merge_github_unavailable"), step
    assert scene.parents(scene.head)[0] == ours
    assert scene.held(scene.head, "a.txt") == "both"


# --- Retry ----------------------------------------------------------------------------------------


def test_a_retry_has_every_round_again(scene: Resolving) -> None:
    conflicting(scene, VERIFIED, cannot(), resolves())
    scene.go().ended()

    assert retry_run(scene.client, scene.run["id"]).status_code == 200
    done = scene.checks()

    assert done["state"] == "completed", done
    [resolved] = scene.merge(done)["output"]["resolved"]
    assert resolved["tested"] == "verify"


def test_a_retry_after_a_failed_check_still_needs_the_resolution_tested(
    scene: Resolving,
) -> None:
    conflicting(scene, UNVERIFIED, resolves())
    done = scene.go().checks(Checks("failed", (FailedCheck("ci", None, None),)))
    scene.github.set_checks(REPO, scene.merge(done)["output"]["head"], Checks("none"))

    assert retry_run(scene.client, scene.run["id"]).status_code == 200
    step = scene.waiting_for_checks()
    number = int(step["output"]["pull_request"].rsplit("/", 1)[1])
    scene.github.open_pull_request_on(REPO, scene.branch, number, head=step["output"]["head"])
    scene.clock.advance(seconds=61)
    done = scene.ended()

    step = scene.merge(done)
    assert step["state"] == "skipped", step
    assert "Nothing tested" in step["skip_reason"]
    assert "merge" not in kinds(scene.github)


# --- Accept ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("phase", ["attempt", "verify", "round"])
def test_accept_puts_the_resolution_back_and_verifies_it_again(
    scene: Resolving, phase: str
) -> None:
    held = scene.tmp_path / "held"
    tagged = "grep -q both a.txt && git tag -f moved main"
    command = tagged if phase == "verify" else "grep -q both a.txt"
    block = f"    resolve:\n      verify:\n        commands:\n          - run: '{command}'\n"
    if phase == "attempt":
        agents = [resolves(wait_for=str(held))]
    elif phase == "round":
        agents = [resolves(text="one\n"), fixes({"a.txt": "both\n"}, wait_for=str(held))]
    else:
        agents = [resolves()]
    ours = conflicting(scene, block, *agents)
    scene.go()
    if phase != "verify":
        scene.until(lambda s: len(s["attempts"]) == (1 if phase == "attempt" else 2))
        wait_for_calls(scene.claude, 2 if phase == "attempt" else 3)
        run_git(scene.repository, "tag", "--force", "moved", "main")
        held.touch()
    done = scene.ended()
    step = failed(scene, done, "refs_changed")
    assert step["can_accept"], step
    assert "puts what the Agent resolved back" in step["accept_note"]
    put_back(scene, ours)

    assert accept(scene.client, scene.run["id"]).status_code == 200
    done = scene.checks()

    assert done["state"] == "completed", done
    step = scene.merge(done)
    [resolved] = step["output"]["resolved"]
    assert resolved["tested"] == "verify"
    assert scene.held(merged_head(scene), "a.txt") == "both"
    assert step["attempts"][-1]["verification"]["passed"] is True
    assert len(step["resolutions"]["resolutions"]) == 1


# --- the Project's switch ---------------------------------------------------------------------


@pytest.mark.parametrize("phase", ["attempt", "waiting"])
def test_nothing_is_merged_once_the_switch_is_off(scene: Resolving, phase: str) -> None:
    ours, release = held_at(scene, phase)
    updated(scene.client, scene.project["id"], merge_without_you=False)
    release.touch()

    done = scene.ended()

    step = scene.merge(done)
    assert step["state"] == "skipped", step
    assert "Let Runs merge without you" in step["skip_reason"]
    assert "merge" not in kinds(scene.github)
    assert scene.pushed is None
    if phase == "attempt":  # the Resolution was finished: it stays
        assert scene.parents(scene.head)[0] == ours
    else:
        assert scene.head == ours


# --- Verify commands that can't start --------------------------------------------------------


def no_verifying(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the supervisor of the Verify commands fail to start."""
    real = records.start_supervisor

    def broken(*args, **kwargs):
        if kwargs.get("verify"):
            raise OSError("no more processes")
        return real(*args, **kwargs)

    monkeypatch.setattr(records, "start_supervisor", broken)


@pytest.mark.parametrize("phase", ["first", "accept"])
def test_verify_commands_that_cannot_start_fail_the_step_put_back_and_retryable(
    scene: Resolving, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    held = scene.tmp_path / "held"
    if phase == "first":
        ours = conflicting(scene, VERIFIED, resolves(), resolves())
        with monkeypatch.context() as broken:
            no_verifying(broken)
            done = scene.go().ended()
    else:
        ours = conflicting(scene, VERIFIED, resolves(wait_for=str(held)), resolves())
        scene.go()
        scene.until(lambda s: s["attempts"])
        wait_for_calls(scene.claude, 2)
        run_git(scene.repository, "tag", "--force", "moved", "main")
        held.touch()
        assert scene.merge(scene.ended())["failure_reason"] == "refs_changed"
        with monkeypatch.context() as broken:
            no_verifying(broken)
            assert accept(scene.client, scene.run["id"]).status_code == 200
            done = scene.ended()

    step = failed(scene, done, "verify_unavailable")
    assert "no more processes" in step["failure_message"]
    put_back(scene, ours)

    assert retry_run(scene.client, scene.run["id"]).status_code == 200
    done = scene.checks()
    assert done["state"] == "completed", done


def test_verify_commands_that_become_unavailable_during_a_round_fail_the_step(
    scene: Resolving, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first commands run and fail; those after the Verify round can't start."""
    held = scene.tmp_path / "held"
    fix = fixes({"a.txt": "both\n"}, wait_for=str(held))
    ours = conflicting(scene, VERIFIED, resolves(text="one\n"), fix)
    scene.go()
    scene.until(lambda s: len(s["attempts"]) == 2)
    wait_for_calls(scene.claude, 3)
    no_verifying(monkeypatch)
    held.touch()

    done = scene.ended()

    failed(scene, done, "verify_unavailable")
    put_back(scene, ours)


# --- limits raised on a Retry -----------------------------------------------------------------


def limits_of_attempts(scene: Resolving) -> list[tuple[int, int]]:
    with Session(scene.client.app.state.runs.engine) as db:
        query = select(Attempt).order_by(col(Attempt.id))
        return [(a.number, a.limits["minutes"]) for a in db.exec(query) if a.limits]


def test_limits_raised_on_a_retry_reach_every_attempt_of_the_rounds_that_follow(
    scene: Resolving,
) -> None:
    """A resolving Attempt, its Verify round and a second round of resolving."""
    held = scene.tmp_path / "held"
    conflicting(
        scene,
        VERIFIED,
        cannot(),
        resolves(text="one\n"),
        fixes({"a.txt": "both\n"}, wait_for=str(held)),
        resolves(text="both again\n"),
    )
    scene.go().ended()
    answer = retry_run(scene.client, scene.run["id"], {"limits": {"minutes": 77}})
    assert answer.status_code == 200, answer.text
    scene.until(lambda s: len(s["attempts"]) == 3)
    wait_for_calls(scene.claude, 4)
    scene.land({"a.txt": "theirs again\n"})
    held.touch()

    done = scene.checks()

    assert done["state"] == "completed", done
    assert [m for _, m in limits_of_attempts(scene)][-3:] == [77, 77, 77]
    assert len(scene.merge(done)["attempts"]) == 4


def test_with_both_blocks_a_retry_after_resolving_offers_limits_for_the_resolving_attempts(
    scene: Resolving,
) -> None:
    conflicting(scene, VERIFIED + "    fix_checks: {}\n", cannot(), resolves())
    scene.go().ended()

    offered = get_run(scene.client, scene.run["id"])["retry"]
    assert "minutes" in offered["limit_names"], offered
    answer = retry_run(scene.client, scene.run["id"], {"limits": {"minutes": 77}})
    assert answer.status_code == 200, answer.text
    done = scene.checks()

    assert done["state"] == "completed", done
    assert limits_of_attempts(scene)[-1][1] == 77


def test_after_an_attempt_that_fixes_checks_no_limits_are_offered_or_taken(
    scene: Resolving,
) -> None:
    cannot_fix = {"outcome": "cannot_fix", "summary": "", "reason": "No.", "questions": ""}
    conflicting(scene, VERIFIED + "    fix_checks: {}\n", resolves(), plays(cannot_fix))
    scene.go()
    head = scene.waiting_for_checks()["output"]["head"]
    number = int(scene.merge()["output"]["pull_request"].rsplit("/", 1)[1])
    scene.github.open_pull_request_on(REPO, scene.branch, number, head=head)
    scene.github.set_checks(REPO, head, Checks("failed", (FailedCheck("ci", None, None),)))
    scene.clock.advance(seconds=61)
    failed(scene, scene.ended(), "merge_check_failed")

    offered = get_run(scene.client, scene.run["id"])["retry"]
    assert (offered["limit_names"], offered["base_limits"]) == ([], {})
    answer = retry_run(scene.client, scene.run["id"], {"limits": {"minutes": 77}})

    assert answer.status_code == 422, answer.text
    assert answer.json()["reason"] == "limit_not_taken"


# --- the description ---------------------------------------------------------------------------


def test_a_description_an_agent_wrote_survives_a_conflict_resolved_before_the_pull_request(
    scene: Resolving, monkeypatch: pytest.MonkeyPatch
) -> None:
    described = """\
  - id: describe
    type: agent
    changes_files: false
    prompt: Describe it.
    output:
      type: object
      required: [description]
      properties: {description: {type: string}}
    pull_request: { body: description }
  - id: ask"""
    plain = flow
    monkeypatch.setitem(
        globals(), "flow", lambda block: plain(block).replace("  - id: ask", described)
    )
    conflicting(
        scene,
        VERIFIED,
        plays({"description": "What the work does."}),
        resolves(text="one\n"),
        fixes({"a.txt": "both\n"}),
    )

    done = scene.go().checks()

    assert done["state"] == "completed", done
    assert "What the work does." in str(
        [write for write in scene.github.writes if write[0] != "merge"]
    )


# --- Steering, and cdeck stopping at the push ---------------------------------------------------


def test_an_attempt_of_a_round_is_steered(scene: Resolving, claude: Path, tmp_path: Path) -> None:
    given = resolves()
    result = given["lines"].pop()
    given["steering"] = [{"lines": [result]}]
    conflicting(scene, VERIFIED, given)
    scene.go()
    run = scene.until(lambda s: s["attempts"] and s["attempts"][0]["can_steer"])
    [attempt] = scene.merge(run)["attempts"]

    answer = scene.client.post(
        f"/api/runs/{scene.run['id']}/steer",
        json={"text": "Keep their wording.", "attempt_id": attempt["id"]},
    )

    assert answer.status_code == 200, answer.text
    done = scene.checks()
    assert done["state"] == "completed", done
    [received] = stand_in_claude.steering_received(claude)
    assert received["message"]["content"] == "Keep their wording."


def test_a_restart_between_the_drop_of_the_record_and_the_end_of_the_push_merges(
    scene: Resolving,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    database_file: Path,
    git: GitCli,
    push_sender: FakePushSender,
) -> None:
    ours = conflicting(scene, VERIFIED, resolves())
    real, stopped = git.push_branch, []

    def stops(worktree: str, branch: str) -> None:
        monkeypatch.setattr(git, "push_branch", real)
        stopped.append(True)
        raise RuntimeError("cdeck stopped")

    monkeypatch.setattr(git, "push_branch", stops)
    scene.go()
    scene.until(lambda s: stopped)
    assert scene.pushed is None
    resolution = scene.head
    first = scene.client

    with restarted(tmp_path, database_file, scene.github, git, push_sender, scene.clock) as again:
        scene.client = again
        done = scene.checks()
        scene.client = first

    assert done["state"] == "completed", done
    assert merged_head(scene) == resolution
    assert scene.parents(resolution)[0] == ours


# --- `tested` (ADR-0073): a commit the step made itself ---------------------------------------


PLAIN_FLOW = flow


def with_tested(block: str) -> str:
    """As `flow`, with a step that says whether the suite passed, which `tested` names."""
    document = yaml.safe_load(PLAIN_FLOW(block))
    suite = {
        "id": "prove",
        "type": "agent",
        "changes_files": False,
        "prompt": "Prove it.",
        "output": {
            "type": "object",
            "required": ["result"],
            "properties": {"result": {"type": "string", "enum": ["passed", "failed"]}},
        },
    }
    document["steps"].insert(1, suite)
    next(s for s in document["steps"] if s["type"] == "merge")["tested"] = "prove.result"
    return yaml.safe_dump(document)


def proved(result: str = "passed") -> dict:
    return plays({"result": result})


@pytest.fixture
def tested(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(globals(), "flow", with_tested)


@pytest.mark.usefixtures("tested")
def test_a_resolution_its_verify_commands_passed_on_counts_as_tested(scene: Resolving) -> None:
    conflicting(scene, VERIFIED, proved(), resolves())

    done = scene.go().checks()

    assert step_of(done, "merge")["state"] == "succeeded", done
    found = done["merge_verdict"]
    assert (found["ready"], found["test"]["holds"]) == (True, True)
    assert found["test"]["commit"] != found["commit"]


@pytest.mark.usefixtures("tested")
def test_a_resolution_a_github_check_passed_on_counts_as_tested(scene: Resolving) -> None:
    conflicting(scene, UNVERIFIED, proved(), resolves())

    done = scene.go().checks(Checks("passed"))

    assert done["state"] == "completed", done
    assert done["merge_verdict"]["ready"] is True


@pytest.mark.usefixtures("tested")
@pytest.mark.parametrize("state", ["passed", "failed"])
def test_a_retry_still_knows_the_resolution_the_merge_step_committed(
    scene: Resolving, state: str
) -> None:
    conflicting(scene, UNVERIFIED, proved(), resolves())
    done = scene.go().checks(Checks("failed", (FailedCheck("ci", None, None),)))
    assert scene.merge(done)["failure_reason"] == "merge_check_failed", done
    resolution = scene.head

    scene.github.set_checks(REPO, resolution, Checks(state))
    assert retry_run(scene.client, scene.run["id"]).status_code == 200
    scene.until(lambda step: step["checks_wait_started_at"])
    scene.clock.advance(seconds=61)
    done = scene.ended()

    assert [s["key"] for s in done["steps"]].count("prove") == 1
    if state == "passed":
        assert scene.merge(done)["state"] == "succeeded", done
    else:
        assert scene.merge(done)["failure_reason"] == "merge_check_failed", done


@pytest.mark.usefixtures("tested")
def test_work_that_did_not_pass_is_neither_resolved_nor_merged(scene: Resolving) -> None:
    ours = conflicting(scene, VERIFIED, proved("failed"), resolves())

    done = scene.go().ended()

    step = step_of(done, "merge")
    assert step["failure_reason"] == "merge_not_tested", done
    assert step["attempts"] == []  # no round begins
    put_back(scene, ours)


@pytest.mark.parametrize("phase", ["attempt", "waiting"])
def test_nothing_is_merged_once_the_track_no_longer_allows_it(scene: Resolving, phase: str) -> None:
    ours, release = held_at(scene, phase)
    lanes(scene.client, scene.project["id"])
    no_longer(scene.client, scene.project["id"], "box_cleared")
    release.touch()

    done = scene.ended()

    step = scene.merge(done)
    assert step["state"] == "skipped", step
    assert "Track" in step["skip_reason"]
    assert "merge" not in kinds(scene.github)
    assert scene.pushed is None
