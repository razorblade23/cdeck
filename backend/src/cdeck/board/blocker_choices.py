"""Which Tasks a Task may be Blocked by, for the Task panel's choice of blocker."""

from sqlmodel import Session

from cdeck.board.blockers import Blockers
from cdeck.board.models import Task
from cdeck.board.task_tree import Node, TaskTree


def blocker_choices(session: Session, task: Task) -> list[Node]:
    """The open Tasks of the Task's Project that may be its blockers, oldest first: every one not
    in Done that the rules for blockers accept (see `Blockers.blocker_refusal`), Child Tasks that
    have no Card included, leaving out those it is Blocked by already. The rules themselves also
    accept a Task in Done, which only isn't offered.
    """
    tree = TaskTree.load(session, [task.project_id])
    waits = Blockers.load(session, [task.project_id], tree)
    held = {b.id for b in waits.blockers_of(task.id)}
    return [
        node
        for node in tree.nodes()
        if node.column != "done"
        and node.id not in held
        and waits.blocker_refusal(node.id, task.id, None) is None
    ]
