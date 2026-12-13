"""Label Triggers, as Sync sees them (ADR-0018).

A Trigger fires when a Sync finds a label on an Issue that its Task did not have stored at the
previous Sync. Nothing is read from GitHub's timeline. A label cdeck's own Issue step wrote is
recorded and never a gain, and the Project's first Sync only sets the baseline. The record is
dropped once a Sync sees the label on the open Issue of a Linked Task, or sees the Issue without it
after the write (see `OwnLabel`).

Sync gives each Issue to a `Detector`, which saves the gains a live Trigger names as
`TriggerFiring`s, in the Sync's own transaction. `Runs.begin_triggered` carries them into Runs.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from datetime import UTC, datetime

from sqlalchemy import delete, update
from sqlmodel import Session, col, select

from cdeck.board.models import Project, utcnow
from cdeck.github import Issue
from cdeck.workflows import files
from cdeck.workflows.files import WorkflowFile
from cdeck.workflows.models import OwnLabel, TriggerFiring
from cdeck.workflows.read_paths import ReadPathPolicy

LIVE, DISABLED, CLASHING = "live", "disabled", "clashing"


def fold(label: str) -> str:
    """GitHub does not tell labels apart by case."""
    return label.casefold()


def states(workflows: Iterable[WorkflowFile]) -> dict[str, str]:
    """The state of each Workflow's Trigger, by file id, for the Workflows of one Project; those
    without a Trigger, or with an invalid file, are left out.

    Two live Triggers naming the same label clash, and neither is then live.
    """
    triggered = [w for w in workflows if w.error is None and w.trigger_label is not None]
    by_label: dict[str, list[WorkflowFile]] = defaultdict(list)
    for workflow in triggered:
        if workflow.trigger_enabled:
            assert workflow.trigger_label is not None
            by_label[fold(workflow.trigger_label)].append(workflow)
    result = {w.id: DISABLED for w in triggered if not w.trigger_enabled}
    for group in by_label.values():
        for workflow in group:
            result[workflow.id] = LIVE if len(group) == 1 else CLASHING
    return result


def states_across_projects(
    workflows: Sequence[WorkflowFile], project_names: Collection[str]
) -> dict[str, str]:
    """The state of each Workflow's Trigger, by file id, for the files of every Project: a clash
    is only between files naming the same Project, and a file clashing in any of them clashes.
    """
    result: dict[str, str] = {}
    for name in project_names:
        for file_id, state in states(w for w in workflows if w.names_project(name)).items():
            if result.get(file_id) != CLASHING:
                result[file_id] = state
    return result


def live_triggers(
    project_name: str,
    project_names: Collection[str],
    backend_names: Collection[str],
    read_paths: ReadPathPolicy,
) -> dict[str, WorkflowFile]:
    """The Workflows with a live Trigger on the Project, read now, by the case-folded label."""
    found = files.read_all(project_names, backend_names, read_paths)
    named = [w for w in found if w.names_project(project_name)]
    state = states(named)
    return {fold(w.trigger_label): w for w in named if state.get(w.id) == LIVE and w.trigger_label}


# --- cdeck's own label writes --------------------------------------------------------------


def record_own_labels(
    db: Session, project_id: int, number: int, labels: Sequence[str]
) -> list[int]:
    """Note that cdeck is about to add these labels to the Issue; the ids of the records."""
    records = [OwnLabel(project_id=project_id, issue_number=number, label=fold(x)) for x in labels]
    db.add_all(records)
    db.commit()
    return [r.id for r in records if r.id is not None]


def mark_own_labels_written(db: Session, ids: Sequence[int]) -> None:
    """Note that the write those records were for has succeeded."""
    db.execute(update(OwnLabel).where(col(OwnLabel.id).in_(ids)).values(written_at=utcnow()))
    db.commit()


def forget_own_labels(db: Session, ids: Sequence[int]) -> None:
    """Take those records back, as the write they were for failed."""
    if ids:
        db.execute(delete(OwnLabel).where(col(OwnLabel.id).in_(ids)))
        db.commit()


class Detector:
    """Finds the gains of one Sync, which holds the write lock throughout."""

    def __init__(
        self,
        db: Session,
        project: Project,
        live: dict[str, WorkflowFile],
        detected_at: datetime,
        read_at: datetime,
    ) -> None:
        """`read_at` is when the Sync began reading GitHub."""
        assert project.id is not None
        self._db = db
        self._project_id = project.id
        self._live = live
        self._detected_at = detected_at
        self._read_at = read_at
        # Only the Project's first Sync, which sets the baseline, fires nothing.
        self._fires = project.last_synced_at is not None
        self._records = list(db.exec(select(OwnLabel).where(OwnLabel.project_id == project.id)))
        self._own: dict[int, set[str]] = defaultdict(set)
        for record in self._records:
            self._own[record.issue_number].add(record.label)

    def forget_removed(self, issues: Iterable[Issue]) -> None:
        """Drop the records of labels an Issue read no longer has, where cdeck's write of the label
        had succeeded before the read began, so that your next adding of it is a gain. `issues`
        are every one the Sync read, open or closed.
        """
        labels = {issue.number: {fold(x) for x in issue.labels} for issue in issues}
        gone = [
            record.id
            for record in self._records
            if record.issue_number in labels
            and record.label not in labels[record.issue_number]
            and record.written_at is not None
            # SQLite hands times back without a zone; they were saved as UTC.
            and record.written_at.replace(tzinfo=UTC) < self._read_at
        ]
        if gone:
            self._db.execute(delete(OwnLabel).where(col(OwnLabel.id).in_(gone)))

    def see(
        self,
        task_id: int,
        number: int,
        title: str,
        body: str,
        labels: Sequence[str],
        stored: Sequence[str] | None,
        *,
        closed: bool = False,
    ) -> None:
        """Compare an Issue's labels with those stored on its Task: `stored` is None for a Task
        with none stored, which has nothing to compare with, and empty for a new Task.

        A gain on a `closed` Issue is a firing like any other, which `Runs.begin_triggered` then
        drops with a note; but only an open Issue drops the records of cdeck's own labels.
        """
        own = self._own.get(number, set())
        folded = {fold(x) for x in labels}
        if own & folded and not closed:  # taken into the baseline now, and the record dropped
            self._db.execute(
                delete(OwnLabel).where(
                    col(OwnLabel.project_id) == self._project_id,
                    col(OwnLabel.issue_number) == number,
                    col(OwnLabel.label).in_(own & folded),
                )
            )
        if stored is None or not self._fires:
            return
        had = {fold(x) for x in stored}
        for label in labels:
            key = fold(label)
            if key in had or key in own or key not in self._live:
                continue
            self._db.add(
                TriggerFiring(
                    project_id=self._project_id,
                    task_id=task_id,
                    issue_number=number,
                    label=label,
                    workflow_id=self._live[key].id,
                    detected_at=self._detected_at,
                    title=title,
                    body=body,
                )
            )
