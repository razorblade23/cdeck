"""The rule for branches and tags other than the Task's after a step that changes files (ADR-0035),
against real repositories whose default branch is `trunk`.
"""

from dataclasses import dataclass, field
from pathlib import Path

import pytest
from git_repository import git

from cdeck.git import GitCli
from cdeck.workflows import checks
from cdeck.workflows.branch_check import OtherBranches

pytestmark = pytest.mark.heavy

OWN = "T-1/mine"


@pytest.fixture(autouse=True)
def no_user_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


@dataclass
class Step:
    """A step at work on its Task's branch, in a repository others work in too."""

    path: Path
    busy: set[str] = field(default_factory=set)
    before: dict[str, str] = field(default_factory=dict)
    made: int = 0
    own_before: str | None = None  # where the step had an Attempt before this one

    def commit(self, branch: str) -> str:
        """A commit on the branch, without checking it out."""
        self.made += 1  # so that no two commits are the same
        args = ("-p", branch, "-m", f"commit {self.made}")
        made = git(self.path, "commit-tree", f"{branch}^{{tree}}", *args)
        self.move(branch, made)
        return made

    def move(self, branch: str, to: str) -> None:
        git(self.path, "update-ref", f"refs/heads/{branch}", to)

    def merge(self, branch: str, other: str) -> None:
        """A merge commit that joins the other branch to the branch."""
        args = ("-p", branch, "-p", other, "-m", "a merge")
        self.move(branch, git(self.path, "commit-tree", f"{other}^{{tree}}", *args))

    def delete(self, branch: str) -> None:
        git(self.path, "update-ref", "-d", f"refs/heads/{branch}")

    def begins(self) -> None:
        self.before = GitCli().refs(str(self.path))

    def failures(self) -> list[str]:
        """The refs that fail the step, which ends now."""
        directory, after = str(self.path), GitCli().refs(str(self.path))
        others = OtherBranches(
            GitCli(),
            directory,
            self.before,
            after,
            OWN,
            self.own_before or self.before[f"refs/heads/{OWN}"],
            lambda branch: branch in self.busy,
            lambda *_: False,
        )
        found = checks.ref_changes(self.before, after, OWN, others.passes)
        return [change["ref"].removeprefix("refs/heads/") for change in found]


@pytest.fixture
def step(tmp_path: Path) -> Step:
    path = tmp_path / "project"
    path.mkdir()
    git(path, "init", "--quiet", "--initial-branch=trunk")
    git(path, "commit", "--quiet", "--allow-empty", "-m", "first")
    step = Step(path)
    step.commit("trunk")
    for branch in (OWN, "other"):
        git(path, "branch", branch)
        step.commit(branch)
    git(path, "tag", "v1")
    step.begins()
    return step


def with_origin(step: Step, tmp_path: Path, *, noted: bool = True) -> None:
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=trunk", str(origin))
    git(step.path, "remote", "add", "origin", str(origin))
    git(step.path, "push", "--quiet", "origin", "trunk")
    if noted:
        git(step.path, "remote", "set-head", "origin", "trunk")
    else:
        git(step.path, "update-ref", "--no-deref", "-d", "refs/remotes/origin/HEAD")


def test_the_default_branch_and_any_other_may_gain_commits(step: Step) -> None:
    step.commit(OWN)
    step.commit("trunk")
    step.commit("other")

    assert step.failures() == []


def test_new_branches_and_tags_pass_whatever_they_are_called(step: Step) -> None:
    git(step.path, "branch", "worktree-agent-1")
    git(step.path, "branch", "backup", OWN)
    git(step.path, "tag", "v2")

    assert step.failures() == []


@pytest.mark.parametrize("busy", [False, True])
def test_a_deleted_branch_passes_only_if_another_branch_holds_its_commit(
    step: Step, busy: bool
) -> None:
    step.busy = {"other"} if busy else set()
    git(step.path, "branch", "renamed", "other")
    step.delete("other")
    assert step.failures() == []

    step.delete("renamed")
    assert step.failures() == ["other"]


def test_a_tag_that_holds_the_commit_of_a_deleted_branch_is_not_enough(step: Step) -> None:
    git(step.path, "tag", "kept", "other")
    step.delete("other")

    assert step.failures() == ["other"]


def test_only_a_busy_tasks_branch_may_be_rewritten(step: Step) -> None:
    step.move("other", "trunk")
    assert step.failures() == ["other"]

    step.busy = {"other"}
    assert step.failures() == []


def test_the_default_branch_may_not_be_rewritten(step: Step) -> None:
    step.busy = {"other"}
    step.move("trunk", "trunk~1")

    assert step.failures() == ["trunk"]


def test_a_moved_and_a_deleted_tag_fail(step: Step) -> None:
    git(step.path, "tag", "--force", "v1", OWN)
    assert step.failures() == ["refs/tags/v1"]

    git(step.path, "tag", "--delete", "v1")
    assert step.failures() == ["refs/tags/v1"]


@pytest.mark.parametrize("branch", ["trunk", "other"])
def test_the_steps_own_commits_may_not_land_on_another_branch(step: Step, branch: str) -> None:
    step.busy = {"other"}
    step.commit(OWN)
    step.merge(branch, OWN)

    assert step.failures() == [branch]


def test_commits_the_task_had_before_the_step_are_not_the_steps_own(step: Step) -> None:
    step.merge("trunk", OWN)  # as you merged the Task's work so far
    step.commit(OWN)

    assert step.failures() == []


def test_a_step_that_merged_the_pulled_default_branch_passes(step: Step, tmp_path: Path) -> None:
    with_origin(step, tmp_path)
    step.commit("trunk")
    git(step.path, "push", "--quiet", "origin", "trunk")  # which notes where `origin` is now
    step.merge(OWN, "trunk")
    step.merge("other", "trunk")  # so did another step

    assert step.failures() == []


def test_steps_that_merge_the_same_commits_of_another_branch_do_not_fail_each_other(
    step: Step,
) -> None:
    git(step.path, "branch", "parent", "trunk")
    step.commit("parent")  # not pushed, and there before the step
    step.begins()
    step.merge(OWN, "parent")
    step.merge("other", "parent")

    assert step.failures() == []


def test_a_commit_of_an_earlier_attempt_of_the_step_is_the_steps_own(step: Step) -> None:
    step.own_before = step.before[f"refs/heads/{OWN}"]
    step.commit(OWN)
    step.begins()  # a Retry or a Verify round
    step.merge("trunk", OWN)
    step.commit(OWN)

    assert step.failures() == ["trunk"]


def test_a_commit_of_the_steps_own_beside_pulled_ones_still_fails(
    step: Step, tmp_path: Path
) -> None:
    with_origin(step, tmp_path)
    step.commit("trunk")
    git(step.path, "push", "--quiet", "origin", "trunk")
    step.merge(OWN, "trunk")
    step.move("trunk", OWN)

    assert step.failures() == ["trunk"]


@pytest.mark.parametrize("origin", ["none", "not noted"])
def test_without_a_known_default_branch_of_origin_nothing_is_excepted(
    step: Step, tmp_path: Path, origin: str
) -> None:
    if origin == "not noted":
        with_origin(step, tmp_path, noted=False)
    step.commit("trunk")
    step.merge(OWN, "trunk")

    assert step.failures() == ["trunk"]


def test_a_commit_git_cannot_read_fails_though_the_task_is_busy(step: Step) -> None:
    step.busy = {"other"}
    step.before["refs/heads/other"] = "1" * 40
    assert step.failures() == ["other"]

    step.delete("other")
    assert step.failures() == ["other"]


def test_only_what_fails_is_listed(step: Step) -> None:
    step.commit("trunk")
    git(step.path, "branch", "new")
    step.move("other", "trunk~1")

    assert step.failures() == ["other"]
