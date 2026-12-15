"""Which Project a command is about: the one named, or the one the current directory belongs to,
as its directory, a subdirectory of it or a Task's Worktree.
"""

import os
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError


def resolve_project(ctx: Context, name: str | None) -> dict[str, Any]:
    projects = ctx.api.get("/projects")
    if name is not None:
        return _named(ctx, projects, name)
    cwd = os.path.realpath(ctx.cwd)
    found = _by_directory(projects, cwd) or _by_worktree(ctx, projects, cwd)
    if found is not None:
        return found
    raise CliError(
        f"{ctx.cwd} is not in a Project or in a Task's Worktree. Run the command from one, or "
        f"name the Project with --project. {_known(projects)}"
    )


def _named(ctx: Context, projects: list[dict], name: str) -> dict[str, Any]:
    for project in projects:
        if project["name"] == name:
            return project
    if any(p["name"] == name for p in ctx.api.get("/projects", archived=True)):
        raise CliError(f"The Project {name!r} is archived. Unarchive it in cdeck first.")
    raise CliError(f"There is no Project named {name!r}. {_known(projects)}")


def _by_directory(projects: list[dict], cwd: str) -> dict[str, Any] | None:
    inside = [p for p in projects if _is_within(cwd, os.path.realpath(p["working_dir"]))]
    # With one Project inside another, the inner is the one meant.
    return max(inside, key=lambda p: len(os.path.realpath(p["working_dir"])), default=None)


def _by_worktree(ctx: Context, projects: list[dict], cwd: str) -> dict[str, Any] | None:
    for project in projects:
        board = ctx.api.get(
            f"/projects/{project['id']}/board", all_done="true", with_children="true"
        )
        for column in ("now", "next", "later", "done"):
            for task in board[column]:
                worktree = task.get("worktree_path")
                if worktree and _is_within(cwd, os.path.realpath(worktree)):
                    return project
    return None


def _is_within(path: str, directory: str) -> bool:
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def _known(projects: list[dict]) -> str:
    names = ", ".join(p["name"] for p in projects)
    return f"The Projects are: {names}." if names else "cdeck has no Projects yet."
