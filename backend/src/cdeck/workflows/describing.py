"""The step that writes the Pull request's description (`pull_request: {body: <field>}` on an Agent
step), and which Steps changed the branch, after which what it wrote no longer counts. The board
imports this, so it imports nothing that imports the board's side of Runs.
"""

from collections.abc import Sequence

from cdeck.workflows import branch_merging, occupancy
from cdeck.workflows.models import MERGE_STEP_TYPE, Attempt, Run, Step


def body_field(step: Step) -> str | None:
    """The field of the Step's output that holds the description, or None for a Step that writes
    none. A Step recorded with no definition is older than the key.
    """
    marked = (step.definition or {}).get("pull_request")
    return marked["body"] if marked else None


def writes_description(step: Step) -> bool:
    return body_field(step) is not None


def changed_branch(
    step: Step, run: Run, attempts: Sequence[Attempt], branch: str | None
) -> bool | None:
    """Whether the Step, with its Attempts by number, changed the Task's `branch`: True, False, or
    None where cdeck can't tell. An Agent step that may change files did so only if the branch
    moved between the start of its first Attempt and its end, as one that only runs a test suite
    need not say `changes_files: false`. Where the Task has had another branch since, it did if it
    ended at a commit that no branch had as it began.
    """
    if step.state == "skipped":
        return False
    if step.type in ("combine", "blockers"):
        return True
    if step.type == MERGE_STEP_TYPE:
        # A round of fixing failed checks changes what the work does; resolving a Conflict with
        # the default branch does not, as when you press for it (ADR-0067, ADR-0068).
        return any(branch_merging.is_fix_attempt(a) for a in attempts)
    if step.type != "agent" or not attempts or not occupancy.step_changes_files(step, run):
        return False
    if step.end_commit is None:
        return None
    if (before := branch_before(attempts[0], branch)) is not None:
        return before != step.end_commit
    refs = attempts[0].refs_before
    return step.end_commit not in refs.values() if refs else None


def branch_before(attempt: Attempt, branch: str | None) -> str | None:
    """Where the branch was as this Attempt's work began. Verifying it again takes a new snapshot
    of the refs, and keeps where the branch was in `began`.
    """
    began = (attempt.verification or {}).get("began")
    return began or (attempt.refs_before or {}).get(f"refs/heads/{branch}")
