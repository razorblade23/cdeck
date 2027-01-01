"""Reading ahead (ADR-0082): as Intake is opened, the texts of its Linked Tasks are read into what
is kept (`kept_issues`), so that the first opening of one doesn't wait for GitHub.

The reads are made in threads of their own, `AT_ONCE` of them, apart from the places for Take ons.
They end with the app, and nothing is said of them but what is logged.
"""

import logging
from collections import deque
from dataclasses import dataclass
from threading import Event, Lock, Thread

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.board import kept_issues, task_numbers, tasks
from cdeck.board.errors import DomainError
from cdeck.board.projects import ensure_not_archived, get_project
from cdeck.github import GitHub
from cdeck.workflows import task_text

logger = logging.getLogger(__name__)

# How many Issues are read at once.
AT_ONCE = 3
THREAD_NAME = "read-ahead"


@dataclass(frozen=True)
class _Wanted:
    """A Task whose text is to be read."""

    key: kept_issues.Key
    project_id: int
    task_id: int


class ReadAhead:
    """The Issues waiting to be read, or being read. Once `stopping` is set, none is begun."""

    def __init__(self, engine: Engine, github: GitHub, stopping: Event) -> None:
        self._engine = engine
        self._github = github
        self._stopping = stopping
        self._lock = Lock()  # never held while anything is read
        self._asked: set[kept_issues.Key] = set()  # those waiting or being read
        self._waiting: deque[_Wanted] = deque()
        self._reading = 0  # the threads at work

    def ask(self, db: Session, project_id: int) -> None:
        """Have the text of each Linked Task with a Card in Intake that has none kept be read, from
        here on in other threads. GitHub is not asked here.

        Raises NotFound for an unknown Project and RuleViolation for an archived one.
        """
        project = get_project(db, project_id)
        ensure_not_archived(project)
        repo = project.github_repo
        if repo is None:
            return
        cards = tasks.intake_cards(db, project_id)
        kept = kept_issues.of(db)
        with self._lock:
            for task in cards:
                number = task.issue_number
                if number is None or kept.get(repo, number) is not None:
                    continue
                key = (repo.casefold(), number)
                if key in self._asked:
                    continue
                assert task.id is not None
                self._asked.add(key)
                self._waiting.append(_Wanted(key, project_id, task.id))
            while self._reading < min(AT_ONCE, len(self._asked)):
                Thread(target=self._work, name=THREAD_NAME, daemon=True).start()
                self._reading += 1

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._waiting or self._stopping.is_set():
                    self._reading -= 1
                    return
                wanted = self._waiting.popleft()
            try:
                self._read(wanted)
            except DomainError as error:
                name = task_numbers.log_name(self._engine, wanted.task_id)
                logger.warning("Reading ahead the text of %s: %s", name, error.message)
            except Exception:
                name = task_numbers.log_name(self._engine, wanted.task_id)
                logger.exception("Reading ahead the text of %s", name)
            finally:
                with self._lock:
                    self._asked.discard(wanted.key)

    def _read(self, wanted: _Wanted) -> None:
        with Session(self._engine) as db:
            since = kept_issues.of(db).mark()  # before the Task is read, as `kept_issues` asks
            cards = tasks.intake_cards(db, wanted.project_id)
            # It may have left Intake while it waited.
            task = next((t for t in cards if t.id == wanted.task_id), None)
            if task is None or task.issue_number is None:
                return
            # Waits for a read of the Issue under way, and asks nothing if one has ended.
            task_text.read_in_intake(db, self._github, task, since, from_kept=True)
