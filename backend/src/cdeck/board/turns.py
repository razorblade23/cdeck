"""What takes turns in a Project. Imports nothing of cdeck but the board's errors, so that any of
the board's rules can.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

from cdeck.board.errors import RuleViolation

_turns: dict[int, Lock] = {}


def turn_to_open(project_id: int) -> Lock:
    """The lock that makes Starts and Resumes in one Project take turns, from the checks to the move
    into Now, so that each sees the Session the one before it got. A change of the Project's working
    directory holds it too, as an opening stores a Worktree of that only at its end, and so does
    the removal of a Worktree, which no Session may open in meanwhile.

    It is taken before the database's write lock: never wait for it while holding that.
    """
    return _turns.setdefault(project_id, Lock())


class TurnTaken(RuleViolation):
    """The refusal of what needs a Project's turn without waiting, while something holds it."""


@contextmanager
def project_turn(project_id: int, *, wait: bool) -> Iterator[None]:
    """Hold the Project's turn (see `turn_to_open`). With `wait`, wait for whatever holds it,
    which can take minutes; without it, raise `TurnTaken` if something does. Take it before the
    database's write lock, never while holding that.
    """
    turn = turn_to_open(project_id)
    if not turn.acquire(blocking=wait):
        raise TurnTaken(
            "session_opening",
            "A Session is being opened, a Worktree removed or the working directory changed in "
            "this Project, so nothing was done: try again once that is through.",
            project_id=project_id,
        )
    try:
        yield
    finally:
        turn.release()
