"""Copying an Issue's labels onto its Task as Labels, once (ADR-0036).

A Task's Labels are cdeck's own. When its Issue first comes onto the board, by Sync or by a hand
Link, the Issue's labels become Labels of origin `copied`, and `Task.labels_copied` records it.
After that the two sets are separate. Unlinking clears the mark, so a Task Linked to another
Issue gets that Issue's labels, as by any hand Link. The copy touches no Trigger: Triggers read
`Task.issue_labels`, not Labels.
"""

from collections.abc import Sequence

from sqlmodel import Session, select

from cdeck.board.labels import TRIAGE_LABELS, TaskLabel, fold, put_label
from cdeck.board.models import Task

# Which Triage label an Issue carrying several is copied with: the first present wins, so the
# most cautious reading is kept.
TRIAGE_ORDER = ("wontfix", "needs-info", "needs-triage", "ready-for-human", "ready-for-agent")
assert set(TRIAGE_ORDER) == set(TRIAGE_LABELS)


def copy_issue_labels(session: Session, task: Task, issue_labels: Sequence[str]) -> None:
    """Put the Issue's labels on the Task as copied Labels, and mark it done. The Task must be
    saved. Labels the Task has stay as they are, and so does its own Triage label. The caller
    owns the transaction.
    """
    held = {x.key for x in session.exec(select(TaskLabel).where(TaskLabel.task_id == task.id))}
    folded = {fold(name): name for name in reversed(issue_labels)}
    chosen = next((x for x in TRIAGE_ORDER if x in folded), None)
    has_triage = any(key in TRIAGE_LABELS for key in held)
    for name in issue_labels:
        key = fold(name)
        if key in TRIAGE_LABELS and (key != chosen or has_triage):
            continue
        if key not in held and name.strip():
            put_label(session, task.id, name, "copied")
            held.add(key)
    task.labels_copied = True
    session.add(task)
