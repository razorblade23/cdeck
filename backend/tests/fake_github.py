from collections.abc import Callable, Collection
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from cdeck.github import ClosedIssue, GitHubError, Issue, Snapshot


class _WatchedIssue:
    """An Issue that calls `on_read` whenever more than its number is read."""

    def __init__(self, issue: Issue, on_read: Callable[[], object]) -> None:
        self.number = issue.number
        self._issue = issue
        self._on_read = on_read

    def __getattr__(self, name: str) -> Any:
        self._on_read()
        return getattr(self._issue, name)


class FakeGitHub:
    """An in-memory GitHub. A test changes it, then syncs over HTTP."""

    def __init__(self) -> None:
        self._open: dict[str, dict[int, Issue]] = {}
        self._closed: dict[str, dict[int, tuple[Issue, ClosedIssue]]] = {}
        # Set to make every read fail with this message.
        self.failure: str | None = None
        # Reading one of these repos raises the given exception, adapter error or not.
        self.crashes: dict[str, Exception] = {}
        # Runs once, after the next read and before it returns or fails.
        self.during_fetch: Callable[[], object] | None = None
        # Runs once, when the text of an open Issue in the next answer is first read, which a
        # Sync or link does while writing it to a Task.
        self.during_write: Callable[[], object] | None = None

    def open_issue(
        self,
        repo: str,
        number: int,
        title: str = "an issue",
        body: str = "",
        labels: tuple[str, ...] = (),
    ) -> None:
        url = f"https://github.com/{repo}/issues/{number}"
        self._open.setdefault(repo, {})[number] = Issue(number, title, body, labels, url)

    def edit_issue(self, repo: str, number: int, **changes: Any) -> None:
        self._open[repo][number] = replace(self._open[repo][number], **changes)

    def close_issue(
        self,
        repo: str,
        number: int,
        reason: str | None = "completed",
        closed_at: datetime | None = None,
    ) -> None:
        closed = ClosedIssue(number, reason, closed_at or datetime.now(UTC))
        self._closed.setdefault(repo, {})[number] = (self._open[repo].pop(number), closed)

    def reopen_issue(self, repo: str, number: int) -> None:
        self._open[repo][number], _ = self._closed[repo].pop(number)

    def remove_issue(self, repo: str, number: int) -> None:
        """Delete an Issue, open or closed, or transfer it away."""
        if self._open[repo].pop(number, None) is None:
            del self._closed[repo][number]

    def remove_repo(self, repo: str) -> None:
        del self._open[repo]

    def rename_repo(self, repo: str, new_name: str) -> None:
        """Move a repo's open Issues to its new name, under which they are then read."""
        for number, issue in self._open.pop(repo).items():
            self.open_issue(new_name, number, issue.title, issue.body, issue.labels)

    def snapshot(self, repo: str, tracked: Collection[int]) -> Snapshot:
        if repo in self.crashes:
            raise self.crashes[repo]
        # GitHub ignores capitalisation in a repo's name.
        names = {name.casefold(): name for name in self._open}
        repo = names.get(repo.casefold(), repo)
        failure = self.failure
        if failure is None and repo not in self._open:
            failure = f"Could not resolve to a Repository with the name '{repo}'."
        open_issues = self._open.get(repo, {})
        closed = self._closed.get(repo, {})
        missing = set(tracked) - open_issues.keys()
        snapshot = Snapshot(
            open_issues=tuple(open_issues.values()),
            closed=tuple(closed[number][1] for number in sorted(missing & closed.keys())),
            gone=frozenset(missing - closed.keys()),
        )
        hook, self.during_fetch = self.during_fetch, None
        if hook is not None:
            hook()
        if failure is not None:
            raise GitHubError(failure)
        return self._watched(snapshot)

    def _watched(self, snapshot: Snapshot) -> Snapshot:
        """The answer, set up to run `during_write` if a test asked for that."""
        hook, self.during_write = self.during_write, None
        if hook is None:
            return snapshot
        pending = [hook]

        def on_read() -> None:
            if pending:
                pending.pop()()

        issues = tuple(_WatchedIssue(issue, on_read) for issue in snapshot.open_issues)
        return replace(snapshot, open_issues=issues)
