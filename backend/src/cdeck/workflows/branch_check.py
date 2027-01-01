"""Whether a branch other than the Task's own may have changed as it did while a step that changes
files ran (ADR-0035). Nothing tells who changed it, so it is judged by what it did: no work may be
lost, and none of the step's own commits may have landed there.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

from cdeck.git import Git, GitError
from cdeck.workflows.checks import HEADS


@dataclass
class OtherBranches:
    """Judges the branches other than `own_branch`, given the commit of every ref before and after
    an Attempt of the step, as `Git.refs` has them.
    """

    git: Git
    directory: str
    before: dict[str, str]
    after: dict[str, str]
    own_branch: str | None
    # Its commit as the step's first Attempt began, which may be before `before`.
    own_before: str | None
    # Whether the branch is that of another Task that was busy meanwhile.
    is_busy: Callable[[str], bool]
    # Whether cdeck's own recorded moves explain how the branch went from one commit to another,
    # given what judges the moves between them that it did not make.
    cdeck_moved: Callable[[str, str, str, Callable[[str, str], bool]], bool]

    def passes(self, branch: str, old: str, new: str | None) -> bool:
        """Whether the branch, by its short name, may have gone from `old` to `new`, or have been
        deleted if that is None. False where git can't tell.
        """
        try:
            if new is None:
                return self.git.is_on_a_branch(self.directory, old)
            return self._may_move(branch, old, new) or self.cdeck_moved(
                branch, old, new, lambda start, end: self._may_move(branch, start, end)
            )
        except GitError:
            return False

    def _may_move(self, branch: str, old: str, new: str) -> bool:
        """Raises GitError where git can't tell: never take that for a rewrite, which may pass."""
        if self._gained_own_commits(old, new):
            return False
        lost = self.git.commits_between(self.directory, new, old)
        return not lost or self.is_busy(branch)

    def _gained_own_commits(self, old: str, new: str) -> bool:
        """Whether the move added commits that the step added to the Task's branch, other than
        those on the default branch of `origin`, which both may have merged after a pull.
        """
        if not self._own_commits:
            return False
        gained = self._own_commits & self.git.commits_between(self.directory, old, new)
        if not gained:
            return False
        published = self.git.known_origin_default(self.directory)
        if published is None:
            return True
        return bool(gained & self.git.commits_between(self.directory, published, new))

    @cached_property
    def _own_commits(self) -> set[str]:
        """The commits the step added to the Task's branch: those on it now that were neither on
        it before the step nor on any other branch, as where it merged one.
        """
        own = f"{HEADS}{self.own_branch}"
        new = self.after.get(own)
        if self.own_before is None or new is None or self.own_before == new:
            return set()
        others = {tip for ref, tip in self.before.items() if ref.startswith(HEADS) and ref != own}
        return self.git.commits_beyond(self.directory, new, {self.own_before, *others})
