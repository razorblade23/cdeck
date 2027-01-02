"""Run children: one Run on a Parent Task that carries out its `ready-for-agent` Child Tasks in
the order their blockers set (ADR-0037).

The plan is worked out here, from the board alone: which Child Tasks are carried out, which are
left out and why, their order and the Workflows that can run on all of them. The Run's definition
is supplied here in code. It is no file: its id can't be a file's name, so nothing Dispatches it
and no file can shadow it. Its Delegate step holds the approved children and their texts itself,
in place of an earlier creating step.

Nothing here reads GitHub except `read_texts`, so that a plan can be worked out again under the
write lock from texts read before it.
"""

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import blockers as blocker_rules
from cdeck.board import claims, intake, labels, merge_progress, task_numbers, track_workflow
from cdeck.board.errors import DomainError, RuleViolation
from cdeck.board.models import Project, Task
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.board.task_tree import TaskTree
from cdeck.board.workflow_listing import unusable_reason, validation_context
from cdeck.db import lock_out_other_changes
from cdeck.github import GitHub
from cdeck.session_host import SessionHost
from cdeck.workflows import approval, files, merge_permission, task_text
from cdeck.workflows.models import RUN_CHILDREN_WORKFLOW_ID, Run
from cdeck.workflows.occupancy import unfinished_task_ids
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.validation_context import ValidationContext

# A Workflow id no file can have (a file's is letters, digits, dots, dashes and underscores).
WORKFLOW_ID = RUN_CHILDREN_WORKFLOW_ID
WORKFLOW_NAME = "Run children"
# What a Child Run records as its Approval: the confirmation of the dialog.
APPROVED_BY = "run_children"
APPROVED_ANSWER = "confirmed"
LABEL = "ready-for-agent"

DELEGATE_ID = "delegate"
JOIN_ID = "join"
COMBINE_ID = "combine"
MERGE_ID = "merge"
NOTIFY_ID = "notify"


@dataclass(frozen=True)
class PlannedChild:
    """A Child Task to carry out, with its text as its Run will hold it."""

    task_id: int
    title: str
    text: approval.TaskText
    labels: tuple[str, ...]
    blocked_by: tuple[int, ...]  # the Child Tasks of the set it builds on, by Task id


@dataclass(frozen=True)
class LeftOut:
    task_id: int
    title: str
    reason: str  # a code
    message: str


@dataclass(frozen=True)
class Offered:
    id: str
    name: str
    description: str | None


@dataclass(frozen=True)
class Plan:
    children: list[PlannedChild]
    left_out: list[LeftOut]
    workflows: list[Offered]  # with the last choice first
    refusal: tuple[str, str] | None  # a code and the words for it
    digest: str
    # Whether the Run may Merge when all children are done, else a code and the words for why not.
    # It is no refusal: the Run can still be begun without Merge. Not in the digest: it is your
    # choice, and `begin` looks at it again.
    merge_unavailable: tuple[str, str] | None = None


def _in_order(ids: list[int], waits: Mapping[int, list[int]]) -> list[int]:
    """The ids with every task after those it waits on, and otherwise in the order given."""
    placed: list[int] = []
    remaining = list(ids)
    while remaining:
        ready = next(i for i in remaining if all(b in placed for b in waits.get(i, [])))
        placed.append(ready)
        remaining.remove(ready)
    return placed


def candidates(
    db: Session,
    parent: Task,
    live: Collection[int],
    claim_keys: dict[int, str] | None,
) -> tuple[list[Task], list[LeftOut]]:
    """The Child Tasks that nothing about themselves rules out, oldest first, and the open or
    Done ones that something does, each with its reason, in the same order.
    """
    assert parent.id is not None
    tree = TaskTree.load(db, [parent.project_id])
    # A Parent Task whose Child Tasks all wait in Intake has none to speak of. Beside others
    # they are named as left out, so that you see why they are not carried out.
    children = tree.children(parent.id) if tree.counted_children(parent.id) else []
    ids = [n.id for n in children]
    tasks = {t.id: t for t in db.exec(select(Task).where(col(Task.id).in_(ids)))}
    held = labels.read_labels(db, ids)
    claimed = claims.claimed_task_ids(db, claim_keys)
    running = unfinished_task_ids(db)
    kept: list[Task] = []
    out: list[LeftOut] = []
    for node in children:
        task = tasks[node.id]
        reason: tuple[str, str] | None = None
        if node.column == "done":
            reason = ("in_done", "It is in Done.")
        elif tree.intake_holder(node.id) is not None:
            reason = (intake.REASON, "It is in Intake. Take it on first.")
        elif not any(label.key == LABEL for label in held[node.id]):
            reason = ("not_ready", f"It does not have the {LABEL} Label.")
        elif node.id in live:
            reason = ("live_session", "It has a live Session.")
        elif node.id in claimed:
            reason = ("claimed", "A Session has a Claim on it.")
        elif node.id in running:
            reason = ("unfinished_run", "It has an unfinished Run.")
        elif merge_progress.run_refusal(db, node.id) is not None:
            reason = (merge_progress.IN_PROGRESS, "It is being merged.")
        elif any(c.column != "done" for c in tree.counted_children(node.id)):
            reason = ("has_open_children", "It is a Parent Task with open Child Tasks of its own.")
        if reason is None:
            kept.append(task)
        else:
            out.append(LeftOut(node.id, task.title, *reason))
    return kept, out


def read_texts(
    db: Session, github: GitHub, tasks: list[Task]
) -> dict[int, approval.TaskText | str]:
    """The text of each Linked Task as GitHub has it now, or why it can't be read."""
    found: dict[int, approval.TaskText | str] = {}
    for task in tasks:
        if task.issue_number is None or task.id is None:
            continue
        try:
            found[task.id] = task_text.read(db, github, task)
        except DomainError as error:
            found[task.id] = error.message
    return found


def _digest(
    children: list[PlannedChild],
    left_out: list[LeftOut],
    blockers_of: Mapping[int, list[int]],
) -> str:
    shown = {
        "children": [
            {
                "task": c.task_id,
                "text": task_text.held_text(c.text),
                "labels": sorted(c.labels),
                "blocked_by": list(c.blocked_by),
                "blockers": sorted(blockers_of.get(c.task_id, [])),
            }
            for c in children
        ],
        "left_out": [[o.task_id, o.reason] for o in left_out],
    }
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()


def plan(
    db: Session,
    parent: Task,
    project: Project,
    live: Collection[int],
    claim_keys: dict[int, str] | None,
    context: ValidationContext,
    texts: Mapping[int, approval.TaskText | str],
) -> Plan:
    """What Run children would carry out on the Parent Task now. `texts` are the texts of the
    Linked Child Tasks as `read_texts` read them; one missing is left out as unread.
    """
    assert parent.id is not None
    kept, left_out = candidates(db, parent, live, claim_keys)
    ready: dict[int, PlannedChild] = {}
    held = labels.read_labels(db, [t.id for t in kept if t.id is not None])
    graph = blocker_rules.Blockers.load(db, [parent.project_id])
    for task in kept:
        assert task.id is not None
        if task.issue_number is None:
            text: approval.TaskText | str = task_text.local_text(db, task)
        else:
            text = texts.get(task.id, "Its Issue was not read.")
        if isinstance(text, str):
            left_out.append(LeftOut(task.id, task.title, "issue_unreadable", text))
            continue
        ready[task.id] = PlannedChild(
            task.id, task.title, text, tuple(label.name for label in held[task.id]), ()
        )
    left_names = {o.task_id: o for o in left_out}
    # A Child Task waits on what blocks it that is not in Done; if that is not carried out here,
    # neither is it, and so on down the graph.
    dropped = True
    while dropped:
        dropped = False
        for task_id in list(ready):
            for blocker in graph.open_blockers(task_id):
                if blocker.id in ready:
                    continue
                cause = left_names.get(blocker.id)
                if cause is not None:
                    message = (
                        f"It is Blocked by T-{blocker.number}, which is left out: "
                        f"{cause.message[:1].lower()}{cause.message[1:]}"
                    )
                    code = "blocked_by_left_out"
                else:
                    message = (
                        f"It is Blocked by T-{blocker.number}, which is neither carried out here "
                        "nor in Done."
                    )
                    code = "blocked_outside"
                entry = LeftOut(task_id, ready[task_id].title, code, message)
                left_out.append(entry)
                left_names[task_id] = entry
                del ready[task_id]
                dropped = True
                break
    waits = {
        task_id: [b.id for b in graph.open_blockers(task_id) if b.id in ready] for task_id in ready
    }
    ordered = [
        PlannedChild(c.task_id, c.title, c.text, c.labels, tuple(sorted(waits[c.task_id])))
        for c in (ready[i] for i in _in_order(sorted(ready), waits))
    ]
    left_out.sort(key=lambda o: o.task_id)
    every = {c.task_id: [b.id for b in graph.blockers_of(c.task_id)] for c in ordered}
    offered = _offered(db, project, [t for t in kept if t.id in ready], context)
    last = project.run_children_workflow
    offered.sort(key=lambda w: w.id != last)
    refusal = _refusal(db, parent, project, ordered, offered)
    return Plan(
        ordered,
        left_out,
        offered,
        refusal,
        _digest(ordered, left_out, every),
        _merge_unavailable(db, project, parent, ordered, left_out),
    )


def _merge_unavailable(
    db: Session,
    project: Project,
    parent: Task,
    children: list[PlannedChild],
    left_out: list[LeftOut],
) -> tuple[str, str] | None:
    """Why the Run can't Merge when all children are done, if it can't: a Project with no GitHub
    repo, one that doesn't let Runs merge without you, a Child Task left out for another reason
    than being in Done or in Intake, which does not count (a Merge would leave it out of what is
    merged), or a Task whose Track may not merge without you (ADR-0088): the Parent Task, a Child
    Task to be carried out, or one whose work is in the Parent's branch already.
    """
    held = merge_permission.refusal(db, project, parent, also=[c.task_id for c in children])
    if held is not None and held.code == "no_repo":
        return (
            "no_repo",
            "The Project has no GitHub repo, and a Run can't merge without one. You can merge "
            "the Parent Task's branch yourself.",
        )
    if held is not None and held.code == "switch_off":
        return (
            "switch_off",
            "The Project does not let Runs merge without you. Turn on Let Runs merge without "
            "you in Edit project.",
        )
    for out in left_out:
        if out.reason not in ("in_done", intake.REASON):
            return (
                "child_left_out",
                f"{task_numbers.name_of(db, out.task_id)} {out.title} is left out, and a Merge "
                f"would leave it out of the Pull request. {out.message}",
            )
    if held is not None:
        return (held.code, f"{held.why} You can merge the Parent Task's branch yourself.")
    return None


def _refusal(
    db: Session,
    parent: Task,
    project: Project,
    children: list[PlannedChild],
    offered: list[Offered],
) -> tuple[str, str] | None:
    if (refused := intake.refusal(db, parent)) is not None:
        return (refused.reason, refused.message)
    if parent.column == "done":
        return ("task_done", "No Run begins on a Task in Done.")
    if not project.parallel_sessions:
        return (
            "parallel_sessions_off",
            "Run children needs Parallel Sessions, which are off in this Project.",
        )
    if parent.id in unfinished_task_ids(db):
        return ("run_unfinished", "This Task already has an unfinished Run.")
    assert parent.id is not None
    if held := blocker_rules.open_blockers(db, parent.id):
        return ("task_blocked", f"The Task is Blocked by {blocker_rules.describe(held)}.")
    if not children:
        return ("nothing_to_run", "No Child Task can be carried out.")
    if not offered:
        return (
            "no_workflow",
            "No Workflow can run on every one of these Child Tasks: one that a Delegate step "
            "may name, that names this Project.",
        )
    return None


def _offered(
    db: Session, project: Project, tasks: list[Task], context: ValidationContext
) -> list[Offered]:
    """The Workflows a Delegate step may name that can run on every one of the Tasks."""
    found = []
    for workflow in files.read_all(context):
        if workflow.error is not None or not workflow.names_project(project.name):
            continue
        assert workflow.document is not None
        if files.has_delegate_step(workflow.document) or files.declares_assessment(
            workflow.document
        ):
            continue
        if any(unusable_reason(workflow, task, project) for task in tasks):
            continue
        found.append(Offered(workflow.id, workflow.name, workflow.description))
    return found


# --- The Run's definition ------------------------------------------------------------------


def definition(
    workflow_id: str,
    document: dict[str, Any],
    children: list[PlannedChild],
    merge: bool = False,
    resolve: bool = False,
) -> dict[str, Any]:
    """The Workflow the Run carries, which holds the children as approved and the child Workflow
    as it was when you confirmed: the Delegate step takes them and their texts from here, and the
    Child Runs carry out that Workflow, whatever its file has become. With `resolve` an Agent may
    resolve the Conflicts of the Combine step and of the Delegate step's Child Runs merging their
    blockers, with no settings of its own (ADR-0038). The Child Runs' Resolution has no Gate.
    """
    index = {c.task_id: n for n, c in enumerate(children)}
    merging: list[dict[str, Any]] = [{"id": MERGE_ID, "type": "merge"}] if merge else []
    return {
        "name": WORKFLOW_NAME,
        "steps": [
            {
                "id": DELEGATE_ID,
                "type": "delegate",
                "workflow": workflow_id,
                "workflow_document": document,
                **({"resolve": {}} if resolve else {}),
                "children": [
                    {
                        "index": n,
                        "task_id": c.task_id,
                        "title": c.title,
                        "body": c.text.body,
                        "blocked_by": [index[b] for b in c.blocked_by],
                        "held": task_text.held_text(c.text),
                    }
                    for n, c in enumerate(children)
                ],
            },
            {"id": JOIN_ID, "type": "join", "delegate": DELEGATE_ID},
            {
                "id": COMBINE_ID,
                "type": "combine",
                "join": JOIN_ID,
                **({"resolve": {}} if resolve else {}),
            },
            *merging,
            {
                "id": NOTIFY_ID,
                "type": "notify",
                "message": "The children are carried out and combined on {{ combine.branch }}.",
            },
        ],
    }


@dataclass(frozen=True)
class ApprovedChild:
    index: int
    task_id: int
    title: str
    body: str
    blockers: tuple[int, ...]  # the places of those it builds on
    held: dict[str, Any]


def approved_children(step: dict[str, Any]) -> list[ApprovedChild] | None:
    """The children a Delegate step of Run children holds; None for any other Delegate step."""
    if "children" not in step:
        return None
    return [
        ApprovedChild(
            c["index"], c["task_id"], c["title"], c["body"], tuple(c["blocked_by"]), c["held"]
        )
        for c in step["children"]
    ]


# --- The two calls -------------------------------------------------------------------------


def preview(
    db: Session, github: GitHub, host: SessionHost, read_paths: ReadPathPolicy, task_id: int
) -> tuple[Task, Plan]:
    """The Parent Task and what Run children would carry out on it now, which the dialog shows.
    The Issues of Linked Child Tasks are read from GitHub.
    """
    parent = get_task(db, task_id)
    live, keys = live_task_ids(host), claims.keys_of(host)
    kept, _ = candidates(db, parent, live, keys)
    texts = read_texts(db, github, kept)
    parent = get_task(db, task_id)
    project = get_project(db, parent.project_id)
    context = validation_context(db, read_paths)
    return parent, plan(db, parent, project, live, keys, context, texts)


def begin(
    ctx: AgentSteps,
    db: Session,
    github: GitHub,
    host: SessionHost,
    read_paths: ReadPathPolicy,
    task_id: int,
    workflow_id: str,
    digest: str,
    merge: bool = False,
    resolve: bool = False,
) -> int:
    """Begin the Run on the Parent Task that carries out the children the preview showed with
    this digest, each Child Run on the Workflow chosen, and return its id. The plan is worked out
    again with other changes locked out, from the Issues read just before, and the Run begins only
    if it is the one that was shown.

    With `merge`, the Run has a Merge step after the Combine step. Whether it may is worked out
    again here with the rest, under the lock: the Project's switch may have been turned off, or a
    Track's box cleared, since the plan was shown.

    With `resolve`, an Agent may resolve the Conflicts of the Combine step (ADR-0038) and of the
    Delegate step's Child Runs merging their blockers. It is kept in
    this Run alone: no part of the digest, and the Project doesn't remember it.

    Raises RuleViolation for what stops it: `parallel_sessions_off`, `run_unfinished`,
    `nothing_to_run`, `no_workflow`, `workflow_not_offered`, `plan_changed` and
    `merge_unavailable`.
    """
    parent = get_task(db, task_id)
    intake.refuse_in_intake(db, parent)  # before anything is read from GitHub
    live, keys = live_task_ids(host), claims.keys_of(host)
    kept, _ = candidates(db, parent, live, keys)
    texts = read_texts(db, github, kept)
    linked = parent.issue_number is not None
    parent_text = task_text.read(db, github, parent) if linked else None

    lock_out_other_changes(db)
    parent = get_task(db, task_id)
    project = get_project(db, parent.project_id)
    ensure_not_archived(project)
    live, keys = live_task_ids(host), claims.keys_of(host)  # no Start comes between now and then
    found = plan(db, parent, project, live, keys, validation_context(db, read_paths), texts)
    if found.refusal is not None:
        raise RuleViolation(*found.refusal)
    if found.digest != digest:
        raise RuleViolation(
            "plan_changed",
            "The Child Tasks, their text, Labels or blockers changed since you were shown them, "
            "so nothing was started. Look at them again.",
        )
    if workflow_id not in {w.id for w in found.workflows}:
        raise RuleViolation(
            "workflow_not_offered",
            f"{workflow_id!r} is not a Workflow that can run on all of these Child Tasks.",
        )
    if merge and found.merge_unavailable is not None:
        raise RuleViolation("merge_unavailable", found.merge_unavailable[1])
    chosen = files.read(workflow_id, validation_context(db, read_paths))
    if chosen is None or chosen.document is None:
        raise RuleViolation(
            "workflow_not_offered", f"{workflow_id!r} is not a Workflow that can be carried out."
        )
    if linked != (parent_text is not None) or (
        parent_text is not None and parent.issue_number != parent_text.number
    ):
        raise RuleViolation("task_changed", "The Task's Issue changed meanwhile.")
    text = parent_text or task_text.local_text(db, parent)
    run = Run(
        task_id=task_id,
        workflow_id=WORKFLOW_ID,
        workflow_name=WORKFLOW_NAME,
        workflow=definition(workflow_id, chosen.document, found.children, merge, resolve),
        **task_text.held_text(text),
        **track_workflow.run_fields(parent, project),
    )
    project.run_children_workflow = workflow_id
    db.add(project)
    return ctx.begin_approved(db, run, parent)
