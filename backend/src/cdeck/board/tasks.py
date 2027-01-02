from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, func, select, update

from cdeck.board import (
    blockers,
    claims,
    intake,
    kinds,
    labels,
    notes,
    now_holds,
    parent_rules,
    pending_links,
    project_drafts,
    routing,
    task_numbers,
    task_tree,
)
from cdeck.board.attached_paths import with_files_added_since
from cdeck.board.authors import Author
from cdeck.board.errors import Forbidden, InvalidInput, RuleViolation
from cdeck.board.label_copy import copy_issue_labels
from cdeck.board.models import (
    BOARD_COLUMNS,
    COLUMNS,
    Dismissal,
    Project,
    Task,
    TaskAlias,
    utcnow,
)
from cdeck.board.parent_rules import ChildrenAnswer, OnDeleting, ParentFinish
from cdeck.board.priority import Priority
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.session_guards import (
    end_session,
    end_session_storing_conversation,
    live_task_ids,
)
from cdeck.board.task_lookup import TaskIdentity, get_same_task, get_task, identity_of
from cdeck.board.task_tree import Node
from cdeck.board.turns import project_turn
from cdeck.board.unlinking import issue_fields, linked_tasks
from cdeck.board.worktrees import (
    check_unfinished_work,
    remove_done_worktree,
    remove_worktree_in_turn,
)
from cdeck.db import lock_out_other_changes
from cdeck.git import Git
from cdeck.github import Issue
from cdeck.session_host import SessionHost
from cdeck.workflows import cancelling, queued_runs, task_deletion
from cdeck.workflows.occupancy import unfinished_task_ids

DONE_LIMIT = 20  # Cards
HANDOFF_NOTE_MAX_LENGTH = 500  # characters


def _clean_title(title: str) -> str:
    title = title.strip()
    if not title:
        raise InvalidInput("title_empty", "A Task needs a title.")
    return title


def read_task(session: Session, task_id: int) -> Task:
    """A Task for display; an archived Project's Tasks are hidden."""
    task = get_task(session, task_id)
    ensure_not_archived(get_project(session, task.project_id))
    return task


def _wip_target(wip_limit: int) -> int:
    """How many Tasks Now aims for: above it, it is over target."""
    return max(1, wip_limit - 1)


def _now_tasks(session: Session) -> list[Task]:
    """The global Now strip: every Project's Now Tasks in position order."""
    return list(
        session.exec(
            select(Task).where(Task.column == "now").order_by(col(Task.position), col(Task.id))
        )
    )


def _project_names(session: Session) -> dict[int, str]:
    return {p.id: p.name for p in session.exec(select(Project))}


def _strip_entry(task: Task, names: dict[int, str]) -> dict[str, Any]:
    note = task.handoff_note
    return {
        **task.model_dump(mode="json"),
        "handoff_note": note and note.model_dump(mode="json"),
        "project_name": names[task.project_id],
    }


@dataclass(frozen=True)
class FoundBoard:
    """What `read_board` found: what goes into the response, and what reading the Tasks needs."""

    columns: dict[str, list[Task]]  # each Column's Tasks, and those of `intake`
    wip: dict[str, Any]
    done_total: int
    done_limit: int
    blocked_total: int
    tree: task_tree.TaskTree
    project_names: dict[int, str]


def read_board(
    session: Session,
    project_id: int,
    all_done: bool = False,
    with_children: bool = False,
    *,
    wip_limit: int,
) -> FoundBoard:
    """The Project's board: the global Now strip, its own Next/Later/Done, and the WIP status.

    `intake` is the Cards of Intake, which is none of the board's Columns: the pages show it apart.
    With `with_children` it has every Task stored there.

    Next and Later are in position order. Done is newest finish first, limited to the last
    `DONE_LIMIT` Cards unless `all_done` is set; `done_limit` is that number, and `done_total` is
    how many it has in all. Child Tasks have no Card outside Now, so they are left out unless
    `with_children` asks for them, in the Column they are stored in. Those in Done take none of the
    Cards' places: they are given as far back as the last of those Cards. `blocked_total` is how
    many of the Project's Tasks not in Done are Blocked, Child Tasks always included.

    Every Column holds its Tasks. For Now, which spans Projects, `project_names` has each
    Project's name by id. `tree` is the Task tree of every Project with a Task here, read once
    for the caller to go on using.
    """
    ensure_not_archived(get_project(session, project_id))
    query = (
        select(Task)
        .where(
            Task.project_id == project_id,
            col(Task.column).in_(("next", "later")),
            True if with_children else _has_card_outside_now(),
        )
        .order_by(col(Task.position), col(Task.id))
    )
    columns: dict[str, list[Task]] = {column: [] for column in BOARD_COLUMNS}
    for task in session.exec(query):
        columns[task.column].append(task)
    now = columns["now"] = _now_tasks(session)
    names = _project_names(session)
    tree = task_tree.TaskTree.load(session, {project_id, *(t.project_id for t in now)})
    done_total = session.exec(
        select(func.count()).select_from(Task).where(*_done_cards(project_id))
    ).one()
    columns["done"] = _done_tasks(session, project_id, all_done, with_children)
    columns["intake"] = _intake_tasks(session, project_id, with_children)
    return FoundBoard(
        columns=columns,
        wip={
            "count": len(now),
            "target": _wip_target(wip_limit),
            "cap": wip_limit,
            "over_target": len(now) > _wip_target(wip_limit),
        },
        done_total=done_total,
        done_limit=DONE_LIMIT,
        blocked_total=blockers.count_blocked(session, project_id, tree),
        tree=tree,
        project_names=names,
    )


def _done_cards(project_id: int) -> tuple[Any, ...]:
    """What makes a Task a Card in the Project's Done: a Child Task there has none."""
    return (
        Task.project_id == project_id,
        Task.column == "done",
        col(Task.parent_id).is_(None),
    )


def _done_tasks(
    session: Session, project_id: int, all_done: bool, with_children: bool
) -> list[Task]:
    """The Project's Done as `read_board` gives it, newest finish first."""
    newest_first = (col(Task.finished_at).desc(), col(Task.id).desc())
    cards = select(Task).where(*_done_cards(project_id)).order_by(*newest_first)
    if not all_done:
        cards = cards.limit(DONE_LIMIT + 1)  # one more, to tell whether any are left out
    found = list(session.exec(cards))
    shown = found if all_done else found[:DONE_LIMIT]
    if not with_children:
        return shown
    everything = select(Task).where(Task.project_id == project_id, Task.column == "done")
    if len(found) > len(shown) and (since := shown[-1].finished_at) is not None:
        child = col(Task.parent_id).is_not(None) & (col(Task.finished_at) >= since)
        everything = everything.where(col(Task.id).in_([task.id for task in shown]) | child)
    return list(session.exec(everything.order_by(*newest_first)))


def _has_card_outside_now() -> Any:
    """What a Task needs, to have a Card in Next or Later: no parent, or a parent in Done. A Child
    Task has a Card only in Now, unless its Parent Task is in Done, which would hide it for good.
    """
    in_done = select(Task.id).where(Task.column == "done")
    return col(Task.parent_id).is_(None) | col(Task.parent_id).in_(in_done)


def _has_card_in_intake() -> Any:
    """What a Task needs, to have a Card in Intake: no parent, or a parent that is not in that
    Column. One under a Parent Task in Intake is inside it.
    """
    in_intake = select(Task.id).where(Task.column == "intake")
    return col(Task.parent_id).is_(None) | col(Task.parent_id).not_in(in_intake)


def count_intake_cards(session: Session) -> list[tuple[int, str, int]]:
    """Each Project with Cards in Intake, with their number: its id, its name and the count.
    Archived Projects are left out, and the Projects are in the order they are listed.
    """
    query = (
        select(Project.id, Project.name, func.count(col(Task.id)))
        .join(Task, col(Task.project_id) == col(Project.id))
        .where(col(Project.archived).is_(False), Task.column == "intake", _has_card_in_intake())
        .group_by(col(Project.id))
        .order_by(col(Project.name))
    )
    return list(session.exec(query))


def _intake_tasks(session: Session, project_id: int, with_children: bool) -> list[Task]:
    """Intake as `read_board` gives it, in position order."""
    if not with_children:
        return _column_tasks(session, project_id, "intake")
    query = select(Task).where(Task.project_id == project_id, Task.column == "intake")
    return list(session.exec(query.order_by(col(Task.position), col(Task.id))))


def _column_tasks(session: Session, project_id: int, column: str) -> list[Task]:
    """A Column's Cards in position order; Now spans all Projects, the others are per Project.

    A Child Task has a Card only in Now, so the others leave it out: it has no place among them,
    unless its Parent Task is in Done. Intake has its own rule (`_has_card_in_intake`).
    """
    query = select(Task).where(Task.column == column)
    if column != "now":
        has_card = _has_card_in_intake() if column == "intake" else _has_card_outside_now()
        query = query.where(Task.project_id == project_id, has_card)
    return list(session.exec(query.order_by(col(Task.position), col(Task.id))))


def intake_cards(session: Session, project_id: int) -> list[Task]:
    """The Project's Cards in Intake, in Card order."""
    return _column_tasks(session, project_id, "intake")


def next_cards(session: Session, project_id: int) -> list[Task]:
    """The Project's Cards in Next, in Card order."""
    return _column_tasks(session, project_id, "next")


def _renumber(session: Session, tasks: list[Task]) -> None:
    for index, task in enumerate(tasks):
        if task.position != index:
            task.position = index
            session.add(task)


@dataclass(frozen=True)
class Swap:
    """A Task swapped out of Now to make room for another, and the Column it went to."""

    task_id: int
    task_number: int
    destination: str
    # The Child Tasks that sending it to Done finished as `wontfix`.
    finished_children: tuple[int, ...] = ()

    @property
    def done_task_ids(self) -> list[int]:
        """The ids of the Tasks the Swap sent to Done, the swapped Task and its finished Child
        Tasks, whose Worktrees are then to be removed once the Swap is committed (see
        `remove_done_worktree`).
        """
        return [self.task_id, *self.finished_children] if self.destination == "done" else []


def runs_before(session: Session, *task_ids: int | None) -> queued_runs.Snapshot:
    """The waiting Runs and blockers of the Projects of these Tasks (None and unknown ids left
    out), as they are before an act that may send them to Done: see `ask_about_runs`.
    """
    found = (session.get(Task, i) for i in task_ids if i is not None)
    return queued_runs.Snapshot.load(session, {t.project_id for t in found if t is not None})


def ask_about_runs(
    before: queued_runs.Snapshot | None,
    answered: Collection[int] | None,
    *,
    moved: Sequence[int] = (),
    swap: Swap | None = None,
    finished_children: Sequence[int] = (),
    wontfix: Sequence[int] = (),
    doing: str = "",
) -> None:
    """Refuse with `queued_runs`, unless `answered` names them all, the Runs that your act starts
    or Cancels, read against `before`: the Tasks `moved` to Done by you, with the Child Tasks
    `finished_children` as `wontfix`, the Tasks given `wontfix`, and the Swap's, if it sent
    one to Done. `doing` names the act, as "Moving T-5 to Done"; a Swap names itself. Call it
    once the act is done but not yet committed, before anything outside the database is touched.
    """
    done = [*moved, *finished_children]
    dropped = [*finished_children, *wontfix]
    if swap is not None:
        done += swap.done_task_ids
        dropped += swap.finished_children if swap.destination == "done" else ()
        if swap.destination == "done" and not moved:
            doing = f"Swapping T-{swap.task_number} out to Done"
    if before is None or not (done or dropped):
        return
    act = queued_runs.Act(done_by_you=tuple(done), wontfix_added=tuple(dropped))
    queued_runs.check_answered(before.affected(act), answered, doing)


def _make_room_in_now(
    session: Session,
    entering: Task | None,
    swap_out_task_id: int | None,
    swap_destination: str | None,
    agent_name: str | None,
    wip_limit: int,
    parent_finish: ParentFinish | None = None,
) -> Swap | None:
    """Enforce the WIP limit for a Task about to enter Now, performing the Swap if one is given.
    A Task sent to Done by it is finished like any other: see `parent_rules.settle_children`.

    Slots held for Tasks whose Sessions are still opening count as taken. `entering` is the Task
    being moved in (None when a new Task is being created). Returns the Swap made, or None if
    there was room. Nothing is changed unless the entry is allowed; the caller commits.
    """
    if swap_destination is not None and swap_destination not in BOARD_COLUMNS[1:]:
        raise InvalidInput(
            "swap_destination_invalid", "A swapped-out Task goes to Next, Later or Done."
        )
    now = _now_tasks(session)
    entering_ids = set() if entering is None else {entering.id}

    def fits(out_id: int | None = None) -> bool:
        """Whether the Task can enter, with `out_id` leaving Now, without passing the cap."""
        leaving = set() if out_id is None else {out_id}
        after = ({t.id for t in now} - leaving) | entering_ids
        taken = now_holds.occupancy(after, moving=leaving | entering_ids)
        return taken + (entering is None) <= wip_limit

    def no_room() -> RuleViolation:
        """Why neither entering nor one Swap gets the Task in."""
        if len(now) > wip_limit:  # as after the limit was lowered
            return RuleViolation(
                "now_over_limit",
                f"Now holds {len(now)} Tasks, more than the WIP limit of {wip_limit}. "
                "Move Tasks out of Now first.",
                target=_wip_target(wip_limit),
                cap=wip_limit,
            )
        return _slot_held(agent_name)

    if fits():
        return None  # room in Now: any swap request is moot
    if swap_out_task_id is None:
        # A Swap is only asked for where Now is full and one would get the Task in.
        if len(now) >= wip_limit and any(fits(t.id) for t in now):
            raise RuleViolation(
                "wip_limit_reached",
                f"Now already holds {len(now)} Tasks.",
                target=_wip_target(wip_limit),
                cap=wip_limit,
                now_tasks=[_strip_entry(t, _project_names(session)) for t in now],
            )
        raise no_room()
    outgoing = get_task(session, swap_out_task_id)
    if outgoing.column != "now" or outgoing.id in entering_ids:
        raise InvalidInput("swap_out_not_in_now", "The Task to swap out must be in Now.")
    ensure_not_archived(get_project(session, outgoing.project_id))
    if not fits(outgoing.id):
        raise no_room()
    destination = swap_destination or "next"
    finished: list[int] = []
    if destination == "done":
        finished = parent_rules.settle_children(session, outgoing, parent_finish, _place_done)
    place_task(session, outgoing, destination, position=0, by_user=True)  # only you swap
    return Swap(outgoing.id, outgoing.number, destination, tuple(finished))


def _place_done(session: Session, task: Task) -> None:
    place_task(session, task, "done", by_user=True)  # for a Child Task you finish with its parent


def _slot_held(agent_name: str | None) -> RuleViolation:
    return RuleViolation(
        "now_slot_held",
        f"A slot in Now is held for a Task whose {agent_name or 'Agent'} is still starting. "
        "Try again in a few seconds.",
    )


def add_task(
    session: Session,
    project_id: int,
    title: str,
    body: str | None,
    column: str,
    position: int | None = None,
    source_idea_id: int | None = None,
    *,
    agent_name: str | None = None,
    wip_limit: int | None = None,
    parent_id: int | None = None,
) -> Task:
    """Add a Task to a Column (bottom unless `position` is given), under `parent_id` if given and
    already checked by the caller, without committing.

    Now is counted across all Projects, and a full one, at `wip_limit`, refuses the Task, naming
    `agent_name`, the Agent whose Session holds a slot there. Only a Task added to Now needs those
    two. Callers own the transaction, so several Tasks can be added all-or-nothing.
    """
    task, _ = _add_task(
        session,
        project_id,
        title,
        body,
        column,
        position=position,
        source_idea_id=source_idea_id,
        agent_name=agent_name,
        wip_limit=wip_limit,
        parent_id=parent_id,
    )
    return task


def _add_task(
    session: Session,
    project_id: int,
    title: str,
    body: str | None,
    column: str,
    *,
    swap_out_task_id: int | None = None,
    swap_destination: str | None = None,
    position: int | None = None,
    source_idea_id: int | None = None,
    agent_name: str | None = None,
    wip_limit: int | None = None,
    parent_id: int | None = None,
    parent_finish: ParentFinish | None = None,
    made_by_agent: bool = False,
) -> tuple[Task, Swap | None]:
    """`add_task`, with a Swap if Now is full and one is given. Returns the Task and the Swap
    made, if one was.
    """
    ensure_not_archived(get_project(session, project_id))
    title = _clean_title(title)
    if column not in COLUMNS:
        raise InvalidInput("column_unknown", f"Unknown Column {column!r}.")
    if position is not None and position < 0:
        raise InvalidInput("position_negative", "Position cannot be negative.")
    swap = None
    if column == "now":
        assert wip_limit is not None, "a Task added to Now needs the WIP limit"
        swap = _make_room_in_now(
            session,
            None,
            swap_out_task_id,
            swap_destination,
            agent_name,
            wip_limit,
            parent_finish,
        )
    task = Task(
        project_id=project_id,
        title=title,
        body=body,
        column=column,
        finished_at=utcnow() if column == "done" else None,
        done_by_user=column == "done",  # only you create a Task in Done
        source_idea_id=source_idea_id,
        parent_id=parent_id,
        made_by_agent=made_by_agent,
    )
    target = _column_tasks(session, project_id, column)
    session.add(task)
    if not _inside_parent(session, task, column):
        target.insert(len(target) if position is None else min(position, len(target)), task)
        _renumber(session, target)
    session.flush()  # later Tasks in the same transaction must see this one (e.g. in the Now count)
    return task, swap


def linked_issue_numbers(session: Session, project_id: int) -> set[int]:
    """The numbers of the Issues that already have a Task in this Project."""
    query = select(Task.issue_number).where(
        Task.project_id == project_id, col(Task.issue_number).is_not(None)
    )
    return set(session.exec(query))


def dismissed_issue_numbers(session: Session, project_id: int) -> set[int]:
    """The numbers of the Issues dismissed in this Project."""
    query = select(Dismissal.issue_number).where(Dismissal.project_id == project_id)
    return set(session.exec(query))


def _issue_content(issue: Issue) -> dict[str, Any]:
    """All the Task fields an Issue supplies, set as for a newly linked open one. Column and order
    are never among them.
    """
    return {"title": issue.title, "body": issue.body or None, **issue_fields(issue)}


def update_linked_task(session: Session, task: Task, issue: Issue) -> None:
    """Bring a Linked Task's title, body, author and URL up to date with its Issue.

    The Issue state and close time last seen are left to the caller, which decides what a change
    of them means. The caller owns the transaction.
    """
    content = _issue_content(issue)
    del content["issue_state"], content["issue_closed_at"]
    if any(getattr(task, field) != value for field, value in content.items()):
        task.sqlmodel_update({**content, "updated_at": utcnow()})
        session.add(task)


def link_issue(session: Session, task: Task, issue: Issue, *, copy_labels: bool = True) -> None:
    """Make a Local Task the Linked Task of an open Issue, keeping its Column, its place among
    the other Tasks there and its source Idea. The Issue's labels become Labels unless
    `copy_labels` is false, as for an Issue made from the Task, where its own stay.

    A Task already holding the Issue is removed, so the Issue has exactly one, and a dismissal
    of the Issue is cancelled. The caller owns the transaction.
    """
    dismissal = session.get(Dismissal, (task.project_id, issue.number))
    if dismissal is not None:
        session.delete(dismissal)
    for other in linked_tasks(session, task.project_id):
        if other.issue_number == issue.number:
            delete_without_dismissing(session, other)
            session.flush()  # the number must be free before `task` takes it
    task.sqlmodel_update({**_issue_content(issue), "updated_at": utcnow()})
    session.add(task)
    session.flush()
    if copy_labels:
        copy_issue_labels(session, task, issue.labels)
    else:
        task.labels_copied = True  # the copy is not to run later either
        session.add(task)


def add_linked_tasks(session: Session, project_id: int, issues: Sequence[Issue]) -> None:
    """Add a Linked Task per open Issue to the bottom of Intake, in the order given: whoever
    filed it, you have not taken it on (ADR-0082). The caller owns the transaction.
    """
    intake_cards = _column_tasks(session, project_id, "intake")
    for issue in issues:
        task = Task(project_id=project_id, column="intake", **_issue_content(issue))
        intake_cards.append(task)
        session.add(task)
        session.flush()  # the copy needs its id
        copy_issue_labels(session, task, issue.labels)
    _renumber(session, intake_cards)


def _release_children(session: Session, task: Task) -> None:
    """Take the Child Tasks out of a Task that is being deleted. Under a Task of its own they pass
    to it, staying where they are. Otherwise an Open one comes onto the board at the bottom of the
    Column its parent was in, or of Later if that was not Next.
    """
    if task.parent_id is not None:
        task_tree.release_children(session, task.id, to=task.parent_id)
        return
    open_children = [
        child
        for child in task_tree.TaskTree.load(session, [task.project_id]).children(task.id)
        if child.column in ("later", "intake")
    ]
    task_tree.release_children(session, task.id)
    session.flush()
    for node in open_children:
        # One in Intake was never taken on, and stays there.
        home = "intake" if node.column == "intake" else task_tree.home_column(task.column)
        place_task(session, get_task(session, node.id), home)


def delete_without_dismissing(session: Session, task: Task) -> None:
    """Delete a Task, leaving its Issue free to come back, and renumber the Column it leaves.

    For deletions the user didn't ask for. The caller owns the transaction.
    """
    others = [t for t in _column_tasks(session, task.project_id, task.column) if t.id != task.id]
    _delete_rows(session, task)
    _renumber(session, others)


def _delete_rows(session: Session, task: Task) -> None:
    """Delete the Task and every row that belongs to it, the one place that knows them all, so
    that a new table of a Task's own is cleaned up here and nowhere else. The foreign keys are
    not enforced by the database. The caller owns the transaction.
    """
    now_holds.note_leaving(session, task.id)
    task_deletion.forget_task(session, task.id)
    labels.delete_for(session, task.id)
    pending_links.delete_for(session, task.id)
    notes.delete_notes_of(session, task.id)
    _release_children(session, task)
    blockers.delete_for(session, task.id)
    claims.delete_for(session, task.id)
    project_drafts.forget_task(session, task.id)
    # Its aliases stay, so that they are never given out again.
    session.exec(
        update(TaskAlias).where(col(TaskAlias.task_id) == task.id).values(task_id=None)  # type: ignore[call-overload]
    )
    session.delete(task)


def create_task(
    session: Session,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    project_id: int,
    title: str,
    body: str | None,
    column: str,
    swap_out_task_id: int | None = None,
    swap_destination: str | None = None,
    *,
    agent_name: str,
    wip_limit: int,
    parent_id: int | None = None,
    finish_children: ChildrenAnswer | None = None,
    blocked_by: Sequence[int] = (),
    runs_answered: Collection[int] | None = None,
    author: Author = Author.USER,
) -> Task:
    """Create a Task at the bottom of its Column (Now is counted across all Projects), under the
    Task `parent_id` if one is given and waiting on the Tasks `blocked_by`, all of the same Project.
    If the parent or a blocker is refused, nothing is created. Under a parent in Intake you are
    refused. An Agent's Task is made in Intake, not taken on, whatever Column it asks for, unless
    its parent is taken on: it is then that Task's Child Task and taken on too (ADR-0082).

    A Swap that sends a Task to Done is refused with `queued_runs` unless `runs_answered` names
    every Queued Run it would start or Cancel (see `ask_about_runs`). Once it is saved, the
    Worktree of a Task a Swap sent to Done is removed if it can be (see `remove_done_worktree`,
    which `changed` is for).
    """
    lock_out_other_changes(session)  # the Columns must not change before the Task is saved
    if parent_id is not None:
        task_tree.check_parent(session, project_id, None, parent_id, open_task=column != "done")
        parent = get_task(session, parent_id)
        if intake.holder(session, parent) is not None:
            if author is not Author.AGENT:
                raise intake.parent_refusal(parent.number)
            column = "intake"
        if column == "next":
            raise _child_not_in_next()
    elif author is Author.AGENT:
        column = "intake"
    blocker_ids = blockers.check_new_blockers(session, project_id, parent_id, blocked_by)
    swapping_to_done = column == "now" and swap_destination == "done"
    before = runs_before(session, swap_out_task_id) if swapping_to_done else None
    task, swap = _add_task(
        session,
        project_id,
        title,
        body,
        column,
        swap_out_task_id=swap_out_task_id,
        swap_destination=swap_destination,
        agent_name=agent_name,
        wip_limit=wip_limit,
        parent_id=parent_id,
        parent_finish=ParentFinish(host, finish_children),
        made_by_agent=author is Author.AGENT,
    )
    for blocker_id in blocker_ids:
        blockers.put_blocker(session, task.id, blocker_id)
    ask_about_runs(before, runs_answered, swap=swap)
    session.commit()
    _remove_swapped_done_worktree(session, host, git, changed, swap)
    session.refresh(task)
    return task


def _child_not_in_next() -> RuleViolation:
    return RuleViolation(
        "child_place_is_parents",
        "A Child Task has no place of its own outside Now: its Parent Task's place decides. "
        "Start it to bring it into Now.",
    )


def set_parent(session: Session, task_id: int, parent_id: int | None, *, author: Author) -> Task:
    """Put the Task under another Task of its Project, or take it out of its parent with None.

    Put under one, a Task in Next or Later leaves the board: it is Open, stored in Later. Taken
    out, an Open Task goes to the bottom of its former parent's Column, or of Later if that is
    not Next. One in Now or Done stays where it is, and one in Intake in that Column.

    An Agent is refused taking an open Task an Agent made out of its parent, unless it is in
    Intake: that would put on the board what you never did (ADR-0082).
    """
    lock_out_other_changes(session)  # the Task must not be deleted before the change is saved
    task = get_task(session, task_id)
    former = task.parent_id
    if (
        author is Author.AGENT
        and parent_id is None
        and former is not None
        and task.made_by_agent
        and task.column not in ("done", "intake")
    ):
        raise Forbidden(
            "agent_forbidden",
            "An Agent may not take a Task that an Agent made out of its Parent Task, which would "
            "put it on the board; only you can.",
        )
    if parent_id is not None and parent_id != task.parent_id:
        blockers.check_parent(session, task, parent_id)
    task_tree.set_parent(session, task, parent_id)
    task.parent_touched = True  # GitHub's parent never replaces what you set or removed
    session.add(task)
    if task.parent_id is not None and task.column in ("next", "later"):
        place_task(session, task, "later")
    elif task.column == "intake" and task.parent_id != former:
        place_task(session, task, "intake")  # it may have gained or lost its Card there
    elif former is not None and task.parent_id is None and task.column == "later":
        home = task_tree.TaskTree.load(session, [task.project_id]).node(former)
        place_task(session, task, task_tree.home_column(home.column if home else "later"))
    session.commit()
    session.refresh(task)
    return task


def update_task(
    session: Session, task_id: int, changes: dict[str, Any], body_from: str | None = None
) -> Task:
    """Apply only the fields present in `changes` (title, body). The Project never changes.
    With `body_from`, the body the edit began from, a changed body keeps the path of every file
    added to the Task's since.

    A Linked Task's title and body come from its Issue, so changing either is refused.
    """
    lock_out_other_changes(session)  # the Task must not be linked before the change is saved
    task = get_task(session, task_id)
    if changes and task.issue_number is not None:
        raise RuleViolation(
            "task_linked",
            f"Issue #{task.issue_number} supplies this Task's title and body.",
            issue_number=task.issue_number,
        )
    if "title" in changes:
        task.title = _clean_title(changes["title"])
    if "body" in changes:
        body = changes["body"]
        if body_from is not None:
            body = with_files_added_since(task.body, body_from, body)
        task.body = body
    task.updated_at = utcnow()
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def set_handoff_note(session: Session, task_id: int, text: str) -> Task:
    """Make the user's text the Task's Handoff note. Empty or blank text clears the note, which is
    an edit too.
    """
    text = text.strip()
    if len(text) > HANDOFF_NOTE_MAX_LENGTH:
        raise InvalidInput(
            "handoff_note_too_long",
            f"A Handoff note takes at most {HANDOFF_NOTE_MAX_LENGTH} characters.",
        )
    lock_out_other_changes(session)  # the note must not change before this one is saved
    task = get_task(session, task_id)
    task.write_handoff_note(text or None, is_excerpt=False, by_user=True, at=utcnow())
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def set_assessment(
    session: Session,
    task_id: int,
    kind: str,
    effort: str,
    areas: list[str],
    reason: str | None,
) -> Task:
    """Set or change the Task's Assessment as the user's own act (ADR-0061): source `you`. It
    begins no Run and needs no Gate, and is refused while the Task has an unfinished Run. The
    Track follows from the Project's rules and is never set. Where it comes out as a Workflow of
    `human`, the `ready-for-human` Label is set as yours; the Label never changes the Assessment.
    """
    lock_out_other_changes(session)  # no Run may begin before the Assessment is saved
    task = get_task(session, task_id)
    _ensure_no_unfinished_run(session, task)
    project = get_project(session, task.project_id)
    if kind not in kinds.names(project):
        raise InvalidInput(
            "kind_unknown",
            f"{project.name} has no Kind {kind}. Its Kinds are {', '.join(kinds.names(project))}.",
        )
    if effort not in routing.EFFORTS:
        raise InvalidInput(
            "effort_unknown",
            f"There is no Effort {effort}. The Efforts are {', '.join(routing.EFFORTS)}.",
        )
    known = {area["name"] for area in project.areas}
    unknown = [a for a in dict.fromkeys(areas) if a not in known]
    if unknown:
        raise InvalidInput(
            "area_unknown",
            f"{project.name} has no Area {', '.join(unknown)}. Its Areas are "
            f"{', '.join(sorted(known)) or 'none'}.",
        )
    task.kind, task.effort = kind, effort
    task.areas = list(dict.fromkeys(areas))
    task.assessment_source, task.assessment_run_id = "you", None
    task.assessment_reason = (reason or "").strip() or None
    task.track_awaits_dispatch = False
    task.updated_at = utcnow()
    session.add(task)
    found = routing.route(task.assessment, project.track_rules)  # type: ignore[arg-type]
    if found.track.workflow == routing.HUMAN:
        labels.put_label(session, task.id, labels.READY_FOR_HUMAN, "user")
    session.commit()
    session.refresh(task)
    return task


def clear_assessment(session: Session, task_id: int) -> Task:
    """Clear the Task's Assessment, which leaves it untriaged, with no source and no reason.
    Refused while the Task has an unfinished Run.
    """
    lock_out_other_changes(session)
    task = get_task(session, task_id)
    _ensure_no_unfinished_run(session, task)
    task.kind = task.effort = None
    task.areas = []
    task.assessment_source = task.assessment_run_id = task.assessment_reason = None
    task.track_awaits_dispatch = False
    task.updated_at = utcnow()
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def set_priority(session: Session, task_id: int, priority: Priority | None) -> Task:
    """Set the Task's own Priority as the user's act (ADR-0087), or take it off with None. It is
    allowed whatever the Task's Runs are doing, and the next look at the Queue goes by it.
    """
    task = get_task(session, task_id)
    task.priority = priority
    task.updated_at = utcnow()
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def _ensure_no_unfinished_run(session: Session, task: Task) -> None:
    if task.id in unfinished_task_ids(session):
        raise RuleViolation("run_unfinished", "This Task has an unfinished Run.")


def delete_task(
    session: Session,
    host: SessionHost,
    git: Git,
    task_id: int,
    stop_session: bool = False,
    discard_unfinished: bool = False,
    children: OnDeleting = "keep",
) -> None:
    """Delete a Task for the user, removing its Worktree and keeping its branch. Deleting a Linked
    Task also dismisses its Issue.

    A Task with a live Session is only deleted with `stop_session`, which stops the Session. One
    whose Worktree holds unfinished work is only deleted with `discard_unfinished`. That is checked
    before the Session is stopped, and again afterwards. A deletion that is refused or fails
    deletes nothing and dismisses no Issue, though a Session it has stopped stays stopped.

    A Task with a Worktree is deleted in its Project's turn, and refused if that is taken.

    Its Child Tasks are kept, passing to its own parent if it has one, unless `children` is
    "delete": then every Task below it goes too, the deepest first. That is checked for all of
    them first, and refused, naming which, while any below has a live Session, an unfinished Run
    or unfinished work in its Worktree; the Task itself is checked as it is alone. Nothing is
    deleted by a refusal.

    Only for deletions the user asks for; for any other, use `delete_without_dismissing`.
    """
    lock_out_other_changes(session)  # the Task must not be linked or Started before it is deleted
    task = get_task(session, task_id)
    if children == "delete":
        below = _check_deleting_below(session, host, git, task, stop_session, discard_unfinished)
        for node in below:
            delete_task(session, host, git, node.id)
        lock_out_other_changes(session)
        task = get_task(session, task_id)
    if task.worktree_path is None:
        _delete_and_dismiss(session, host, task, _ensure_stop_confirmed(host, task, stop_session))
        return
    identity = identity_of(task)
    session.rollback()  # the turn is taken before the write lock
    with project_turn(identity[0], wait=False):
        _delete_with_worktree(
            session, host, git, task_id, identity, stop_session, discard_unfinished
        )


def _check_deleting_below(
    session: Session,
    host: SessionHost,
    git: Git,
    task: Task,
    stop_session: bool,
    discard_unfinished: bool,
) -> list[Node]:
    """What is to be deleted with the Task, the deepest first, once all of it, the Task included,
    is known to be deletable. Refuses otherwise, changing nothing. Holds no write lock on return.
    """
    below = parent_rules.below_for_deletion(session, task)
    worktrees = {
        t.id: t.worktree_path
        for t in session.exec(select(Task).where(col(Task.id).in_([n.id for n in below])))
        if t.worktree_path is not None
    }
    own_worktree = task.worktree_path
    _ensure_stop_confirmed(host, task, stop_session)
    parent_rules.check_free_to_delete(session, host, git, below, worktrees)
    if own_worktree is not None:
        check_unfinished_work(git, task.id, own_worktree, discard_unfinished)
    return below


def _delete_with_worktree(
    session: Session,
    host: SessionHost,
    git: Git,
    task_id: int,
    identity: TaskIdentity,
    stop_session: bool,
    discard_unfinished: bool,
) -> None:
    """`delete_task` for a Task that had a Worktree, in its Project's turn. git is asked with no
    write lock held.
    """
    lock_out_other_changes(session)
    task = get_same_task(session, task_id, identity)
    worktree = task.worktree_path
    if worktree is None:  # it was removed before the turn was taken
        _delete_and_dismiss(session, host, task, _ensure_stop_confirmed(host, task, stop_session))
        return
    _ensure_stop_confirmed(host, task, stop_session)
    session.rollback()
    check_unfinished_work(git, task_id, worktree, discard_unfinished)  # before any stop
    lock_out_other_changes(session)
    task = get_same_task(session, task_id, identity)
    if _ensure_stop_confirmed(host, task, stop_session):
        end_session_storing_conversation(session, host, task_id)
    session.commit()  # the Task keeps that conversation if its removal goes no further
    remove_worktree_in_turn(  # which checks again
        session, host, git, task_id, identity, discard_unfinished=discard_unfinished
    )
    lock_out_other_changes(session)
    task = get_same_task(session, task_id, identity)
    # Nothing is asked that could refuse now that the Worktree is gone. The Task had no live
    # Session at its removal, and none can open while the turn is held.
    _delete_and_dismiss(session, host, task, live=False)


def _ensure_stop_confirmed(host: SessionHost, task: Task, stop_session: bool) -> bool:
    """Whether the Task has a live Session, refusing to delete one that does without
    `stop_session`.
    """
    live = task.id in live_task_ids(host)
    if live and not stop_session:
        raise RuleViolation(
            "delete_needs_stop",
            f"The Task {task.title!r} has a live Session, which deleting the Task would stop.",
            task_id=task.id,
            task_title=task.title,
            attach_command=host.attach_command(task.id),
        )
    return live


def _delete_and_dismiss(session: Session, host: SessionHost, task: Task, live: bool) -> None:
    """Delete the Task, stopping its Session if it has a `live` one, dismiss its Issue if it has
    one, and commit. The caller holds the write lock.
    """
    task_id = task.id
    if task.issue_number is not None:
        session.merge(Dismissal(project_id=task.project_id, issue_number=task.issue_number))
    _delete_rows(session, task)
    if live:
        session.flush()  # nothing may be left to fail in the database once the Agent is stopped
        end_session(host, task_id)  # first: no Session may outlive its Task
    session.commit()


def move_task(
    session: Session,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    task_id: int,
    column: str,
    position: int,
    swap_out_task_id: int | None = None,
    swap_destination: str | None = None,
    stop_session: bool = False,
    finish_children: ChildrenAnswer | None = None,
    *,
    agent_name: str,
    wip_limit: int,
    runs_answered: Collection[int] | None = None,
) -> Task:
    """Move a Task to `column` at `position` (past the end means the bottom).

    The source and target Columns are renumbered in the same transaction. Entering a full Now
    is refused unless `swap_out_task_id` names a Now Task to push out (to `swap_destination`,
    Next by default), in which case both moves happen together.

    A Task with open Child Tasks is only moved to Done once `finish_children` says to finish them
    as `wontfix` (see `parent_rules.settle_children`), which is refused if one has a Session or
    an unfinished Run. The same holds for a Task a Swap sends there.

    A move that sends Tasks to Done, itself or by its Swap, is then refused with `queued_runs`
    unless `runs_answered` names every Queued Run it would start or Cancel (see `ask_about_runs`).

    A move leaves Sessions running. Only a move to Done with `stop_session` also stops the Task's
    own Session, and if that fails nothing is moved.

    A Task in Intake is not moved at all (`task_in_intake`), and none is moved into it.

    Once the move is saved, the Worktree of a Task it brought into Done, or whose Session it
    stopped there, is removed if it can be (see `remove_done_worktree`, which `changed` is
    for).
    """
    lock_out_other_changes(session)  # the Columns must not change before the move is saved
    task = get_task(session, task_id)
    ensure_not_archived(get_project(session, task.project_id))
    if column not in BOARD_COLUMNS:
        raise InvalidInput("column_unknown", f"Unknown Column {column!r}.")
    if position < 0:
        raise InvalidInput("position_negative", "Position cannot be negative.")
    intake.refuse_in_intake(session, task)
    source = task.column
    if task.parent_id is not None and column in ("next", "later") and source not in ("now", "done"):
        raise _child_not_in_next()  # out of Now it goes back into its parent, and nowhere else
    parent_finish = ParentFinish(host, finish_children)
    to_done = column == "done" and source != "done"
    swap = None
    before = None
    if to_done or (column == "now" and source != "now" and swap_destination == "done"):
        before = runs_before(session, task_id, swap_out_task_id)
    if column == "now" and source != "now":
        swap = _make_room_in_now(
            session,
            task,
            swap_out_task_id,
            swap_destination,
            agent_name,
            wip_limit,
            parent_finish,
        )
    finished: list[int] = []
    if to_done:
        finished = parent_rules.settle_children(session, task, parent_finish, _place_done)
    place_task(session, task, column, position, by_user=True)  # an Agent may not move to Done
    ask_about_runs(
        before,
        runs_answered,
        moved=[task_id] if to_done else [],
        swap=swap,
        finished_children=finished,
        doing=f"Moving {task_numbers.name_of(session, task_id)} to Done",
    )
    stopping = stop_session and column == "done"
    if stopping:
        end_session_storing_conversation(session, host, task.id)
    session.commit()
    if column == "done" and (to_done or stopping):
        remove_done_worktree(session, host, git, changed, task_id)
    for child_id in finished:
        remove_done_worktree(session, host, git, changed, child_id)
    _remove_swapped_done_worktree(session, host, git, changed, swap)
    return get_task(session, task_id)


def _remove_swapped_done_worktree(
    session: Session,
    host: SessionHost,
    git: Git,
    changed: Callable[[], object],
    swap: Swap | None,
) -> None:
    """Once a Swap is committed, remove the Worktree of the Task it sent to Done if it can be."""
    if swap is not None:
        for task_id in swap.done_task_ids:
            remove_done_worktree(session, host, git, changed, task_id)


def move_into_now(
    session: Session,
    task: Task,
    swap_out_task_id: int | None,
    swap_destination: str | None,
    *,
    agent_name: str,
    wip_limit: int,
    parent_finish: ParentFinish | None = None,
) -> Swap | None:
    """Move a Task to the bottom of Now, with a Swap if Now is full and one is given.

    Returns the Swap made, if one was. A Task already in Now keeps its place. The caller owns the
    transaction.
    """
    if task.column == "now":
        return None
    swap = _make_room_in_now(
        session, task, swap_out_task_id, swap_destination, agent_name, wip_limit, parent_finish
    )
    place_task(session, task, "now")
    return swap


def _parent_is_in_done(session: Session, task: Task) -> bool:
    parent = None if task.parent_id is None else session.get(Task, task.parent_id)
    return parent is not None and parent.column == "done"


def _inside_parent(session: Session, task: Task, column: str) -> bool:
    """Whether the Task has no Card in `column`, being inside its Parent Task. A Child Task has
    one in Now, in Later or Next if its Parent Task is in Done, and in Intake if its Parent Task
    is not there.
    """
    if task.parent_id is None or column == "now":
        return False
    if column == "intake":
        parent = session.get(Task, task.parent_id)
        return parent is not None and parent.column == "intake"
    return not (column in ("next", "later") and _parent_is_in_done(session, task))


def place_task(
    session: Session,
    task: Task,
    column: str,
    position: int | None = None,
    finished_at: datetime | None = None,
    by_user: bool = False,
) -> None:
    """Put a Task in `column` (bottom unless `position` is given), renumbering what changes.

    A Task entering Done is finished at `finished_at` (now by default), and `by_user` says it is
    you who put it there from cdeck's pages, not an Agent's finish or a Sync (ADR-0040). The WIP
    limit isn't checked here. The caller owns the transaction, and, once it has committed a Task
    into Done, is to call `remove_done_worktree`. A Task that arrives in Now, Next or Later is
    taken on, if it wasn't.
    """
    source = task.column
    # A Child Task has a Card only in Now; out of it, it is Open, which is stored as Later.
    if task.parent_id is not None and column in ("next", "later"):
        column = "later"
    # Unless its Parent Task is in Done: then it is not inside it, and has a Card in Later.
    hidden = _inside_parent(session, task, column)
    if column in ("now", "next", "later") and task.taken_on_at is None:
        task.taken_on_at = utcnow()
    if source != column:
        task.worktree_unfinished = False  # what was found before says nothing any more
        now_holds.note_leaving(session, task.id)
    if source != column or hidden:
        _renumber(
            session, [t for t in _column_tasks(session, task.project_id, source) if t.id != task.id]
        )
    if column == "done" and source != "done":
        task.finished_at = finished_at or utcnow()
        task.done_by_user = by_user
        cancelling.cancel_unfinished_runs(session, task.id, cancelling.TASK_DONE)
        cancelling.give_up_failed_runs(session, task.id)
        claims.end_for(session, [task.id])
    elif column != "done":
        task.finished_at = None
        if source == "done":
            task.left_done_at = utcnow()  # a merge before this says nothing of the new work
            task.done_by_user = False
            task.merged_pull_request_at = None
            task.merge_commit = None
            task.branch_in_default = False
    task.column = column
    task.updated_at = utcnow()
    session.add(task)
    if not hidden:
        target = [t for t in _column_tasks(session, task.project_id, column) if t.id != task.id]
        target.insert(len(target) if position is None else min(position, len(target)), task)
        _renumber(session, target)
    if column == "done" and source != "done":
        cancelling.cancel_runs_waiting_for_dropped(session, task)  # one that is `wontfix` already
