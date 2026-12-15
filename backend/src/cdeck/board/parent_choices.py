"""Which Tasks a Task may be put under, for the Task panel's choice of parent."""

from sqlmodel import Session

from cdeck.board.blockers import Blockers
from cdeck.board.models import Task
from cdeck.board.task_tree import Node, TaskTree


def parent_choices(session: Session, task: Task) -> list[Node]:
    """The open Tasks of the Task's Project that may become its parent, oldest first: every one
    not in Done, leaving out the Task, the Tasks below it, which would form a loop, and any that
    the rule for blockers refuses (see `blockers.check_parent`).
    """
    tree = TaskTree.load(session, [task.project_id])
    waits = Blockers.load(session, [task.project_id], tree)
    moving = [task.id, *tree.descendants(task.id)]
    found = []
    for node in tree.nodes():
        if node.column == "done" or tree.would_loop(task.id, node.id):
            continue
        above = [node.id, *tree.ancestors(node.id)]
        if any(waits.related(x, y) for x in moving for y in above):
            continue
        found.append(node)
    return found
