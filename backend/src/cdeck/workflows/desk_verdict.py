"""What the Desk says of a Run's verdict (ADR-0073). It reads the verdict through `merge_verdict`
and asks git one thing for a Project, its branches, to tell whether a later commit ended it.
"""

from typing import Literal

from cdeck.board.models import Project, Task
from cdeck.git import Git, GitError
from cdeck.workflows import merge_verdict
from cdeck.workflows.models import Run

# `ready`: ready to merge; `not_ready`: not, so it needs you; `held`: not, but that asks nothing
# of you, as the Run changed no file or your Answer ended it.
Standing = Literal["ready", "not_ready", "held"]


class DeskVerdicts:
    """The verdicts of one read of the Desk: each Project's branches are read at most once."""

    def __init__(self, git: Git) -> None:
        self._git = git
        self._refs: dict[str, dict[str, str]] = {}

    def of_completed(self, run: Run, task: Task, project: Project) -> Standing | None:
        """How a Completed Run stands; None where it is not judged, or where its verdict has
        ended: the branch has commits since, or can't be read.
        """
        verdict = merge_verdict.read(run)
        if verdict is None:
            return None
        if not verdict.ready and (verdict.ended_by_answer or not verdict.changed_files):
            return "held"  # a Run that changed nothing may have no branch at all
        head = self._head(project.working_dir, task.worktree_branch)
        if head is None or verdict.commit not in (None, head):
            return None
        return "ready" if verdict.ready else "not_ready"

    def _head(self, directory: str, branch: str | None) -> str | None:
        if branch is None:
            return None
        if directory not in self._refs:
            try:
                self._refs[directory] = self._git.refs(directory)
            except GitError:
                self._refs[directory] = {}
        return self._refs[directory].get(f"refs/heads/{branch}")
