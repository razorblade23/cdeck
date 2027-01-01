"""Reading the Comments of a Linked Task's Issue. They are read from GitHub each time they are
asked for here, and never stored. Those that a Task in Intake is taken on by are kept in memory
(`kept_issues`).
"""

import logging

from sqlmodel import Session

from cdeck.board import task_numbers
from cdeck.board.errors import NotFound, RuleViolation, UpstreamFailure
from cdeck.board.projects import get_project, require_repo
from cdeck.board.tasks import read_task
from cdeck.github import Comments, GitHub, GitHubError

logger = logging.getLogger(__name__)

START_TIME_LIMIT_SECONDS = 10  # in total, for a Start to wait for the Comments


def read_comments(
    session: Session, github: GitHub, task_id: int, time_limit: float | None = None
) -> Comments:
    """The Comments of the Linked Task's Issue; a Local Task has none to ask for.

    Commits the session before reading GitHub, which gets `time_limit` seconds in all, if given.
    """
    task = read_task(session, task_id)
    number = task.issue_number
    if number is None:
        raise RuleViolation("task_not_linked", "This Task is not linked to an Issue.")
    repo = require_repo(get_project(session, task.project_id))
    session.commit()  # no transaction stays open while GitHub is read
    try:
        return github.comments(repo, number, time_limit)
    except GitHubError as error:
        raise UpstreamFailure("github_unreadable", str(error)) from error


def read_comments_for_start(session: Session, github: GitHub, task_id: int) -> Comments | None:
    """The Comments to tell a new conversation about, or None if they could not be read in time.

    Never fails for want of them, as the Start goes ahead without. A Task that may not be read is
    None too, for the Start itself to refuse if it still must.
    """
    try:
        return read_comments(session, github, task_id, START_TIME_LIMIT_SECONDS)
    except UpstreamFailure as error:
        logger.warning(
            "Starting %s without its Comments: %s",
            task_numbers.log_name(session.get_bind(), task_id),
            error,
        )
    except (NotFound, RuleViolation) as error:
        logger.info(
            "Not reading the Comments of %s: %s",
            task_numbers.log_name(session.get_bind(), task_id),
            error,
        )
    except Exception:
        logger.exception(
            "Starting %s without its Comments", task_numbers.log_name(session.get_bind(), task_id)
        )
    return None
