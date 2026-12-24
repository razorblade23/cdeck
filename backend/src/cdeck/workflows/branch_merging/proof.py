"""Whether a Resolution that a branch holds was tested (ADR-0068). It looks at what every Merge
step and every press made of the Task's Conflicts, in any Run, as a later Run's work lands on top
of what an earlier one left. A Merge step and the Merge dialog ask here, so that they agree.
"""

from dataclasses import dataclass

from sqlmodel import Session, col, select

from cdeck.git import Git, GitError, MergeRefused
from cdeck.workflows.branch_merging.record import ROUNDS_STEP_TYPES, resolution_of
from cdeck.workflows.models import Attempt, Run, Step


@dataclass(frozen=True)
class TaskResolutions:
    made: frozenset[str] = frozenset()  # the merge commits of the Resolutions
    verified: frozenset[str] = frozenset()  # the commits their Verify commands passed on


def task_resolutions(db: Session, task_id: int) -> TaskResolutions:
    """Of the Task's Merge steps and presses, those kept for an Accept included."""
    attempts = db.exec(
        select(Attempt)
        .join(Step, col(Step.id) == col(Attempt.step_id))
        .join(Run, col(Run.id) == col(Step.run_id))
        .where(Run.task_id == task_id, col(Step.type).in_(ROUNDS_STEP_TYPES))
    ).all()
    made = (resolution_of(a) for a in attempts)
    verified = (a.verification for a in attempts if a.verification is not None)
    return TaskResolutions(
        frozenset(r["merge_commit"] for r in made if r is not None),
        frozenset(v["commit"] for v in verified if v.get("passed") and "commit" in v),
    )


def tested(
    git: Git,
    worktree: str,
    branch: str,
    head: str,
    found: TaskResolutions,
    check_succeeded: bool,
) -> bool | None:
    """None where `head` holds no Resolution that the default branch lacks. Otherwise whether it
    was tested: the Verify commands passed on that very commit, or a GitHub check succeeded on it
    (`check_succeeded`). Where it can't be told what the default branch holds, a Resolution `head`
    holds counts as one it lacks.
    """
    if not found.made:
        return None
    try:
        default = git.merge_target_commit(worktree, branch)
        holds = bool(git.commits_between(worktree, default, head) & found.made)
    except (GitError, MergeRefused):
        holds = any(git.commit_contains(worktree, head, made) for made in found.made)
    if not holds:
        return None
    return check_succeeded or head in found.verified
