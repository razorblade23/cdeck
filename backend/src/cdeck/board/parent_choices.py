"""Which Tasks a Task may be put under, for the Task panel's choice of parent."""

from sqlmodel import Session

from cdeck.board.blockers import Blockers
from cdeck.board.models import Task
from cdeck.board.task_tree import Node, TaskTree


def parent_choices(session: Session, task: Task) -> list[Node]:
    """The open Tasks of the Task's Project that may become its parent, oldest first: every one
    not in Done, leaving out the Task, the Tasks below it, which would form a loop, any that
    the rule for blockers refuses (see `Blockers.parent_refusal`), and, for a Task that is open
    and taken on or has such a Task below it, those in Intake.
    """
    tree = TaskTree.load(session, [task.project_id])
    waits = Blockers.load(session, [task.project_id], tree)
    on_the_board = tree.keeps_on_board(task.id)
    return [
        node
        for node in tree.nodes()
        if node.column != "done"
        and not tree.would_loop(task.id, node.id)
        and waits.parent_refusal(task.id, node.id) is None
        and not (on_the_board and tree.intake_holder(node.id) is not None)
    ]
