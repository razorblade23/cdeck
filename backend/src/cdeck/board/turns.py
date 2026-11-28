"""What takes turns in a Project. Imports nothing of cdeck, so that any of the board's rules can."""

from threading import Lock

_turns: dict[int, Lock] = {}


def turn_to_open(project_id: int) -> Lock:
    """The lock that makes Starts and Resumes in one Project take turns, from the checks to the move
    into Now, so that each sees the Session the one before it got. A change of the Project's working
    directory holds it too, as an opening stores a Worktree of that only at its end.

    It is taken before the database's write lock: never wait for it while holding that.
    """
    return _turns.setdefault(project_id, Lock())
