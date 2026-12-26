"""The Worktrees made for openings that are still under way.

A Task is given its new Worktree only once its Session's launch has succeeded, yet the Agent runs
in it from the start of the launch. Until then `cdeck task`, run there, finds the Project by what
is held here. It is held in memory, as cdeck is one process.
"""

from dataclasses import dataclass


@dataclass(frozen=True, eq=False)  # each is only itself
class OpeningWorktree:
    project_id: int
    path: str


_openings: set[OpeningWorktree] = set()


def add(project_id: int, path: str) -> OpeningWorktree:
    opening = OpeningWorktree(project_id, path)
    _openings.add(opening)
    return opening


def remove(opening: OpeningWorktree) -> None:
    _openings.discard(opening)


def under_way() -> list[OpeningWorktree]:
    return list(_openings)
