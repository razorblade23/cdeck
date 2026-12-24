"""Warnings of Verify commands whose `dir` a Project doesn't have (T-928).

It looks at the file system, so `files.check` doesn't call it: only what shows the warnings does.
It is never an error, as a Task may make the directory.
"""

import os
import stat
from collections.abc import Mapping

from cdeck.workflows import files


def warnings(workflow: files.WorkflowFile, working_dirs: Mapping[str, str]) -> list[str]:
    """A plain sentence for each Step, `dir` and Project the file names where `dir` is no directory
    in the Project's working directory, which `working_dirs` gives by name. An invalid file has
    none.
    """
    if workflow.error is not None or workflow.document is None:
        return []
    directories = dict.fromkeys(
        (step["id"], command.dir)
        for step in files.walk(workflow.document["steps"])
        # An Agent step's own `verify`, or that of a Merge step's `resolve`.
        for _, settings in files.agent_settings(step)
        if (verify := files.verify_of(settings)) is not None
        for command in verify.commands
        if command.dir != "."
    )
    projects = [p for p in dict.fromkeys(workflow.projects or ()) if p in working_dirs]
    return [
        f"Step {step_id!r} runs a Verify command in {directory!r}, which {project} doesn't have."
        for step_id, directory in directories
        for project in projects
        if _is_missing(working_dirs[project], directory)
    ]


def _is_missing(working_dir: str, directory: str) -> bool:
    """Whether `directory` is certainly no directory in `working_dir`: False where that can't be
    told, or where it leads outside, which is not looked at.
    """
    try:
        if not os.path.isdir(working_dir) or not os.access(working_dir, os.R_OK | os.X_OK):
            return False
        path = os.path.join(working_dir, directory)
        root = os.path.realpath(working_dir)
        if os.path.commonpath([root, os.path.realpath(path)]) != root:
            return False
        return not stat.S_ISDIR(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):  # ValueError: a NUL in the path
        return False
