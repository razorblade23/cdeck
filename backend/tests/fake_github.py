from collections.abc import Callable
from dataclasses import replace
from typing import Any

from cdeck.github import GitHubError, Issue, Snapshot


class FakeGitHub:
    """An in-memory GitHub. A test changes it, then syncs over HTTP."""

    def __init__(self) -> None:
        self._open: dict[str, dict[int, Issue]] = {}
        # Set to make every read fail with this message.
        self.failure: str | None = None
        # Reading one of these repos raises the given exception, adapter error or not.
        self.crashes: dict[str, Exception] = {}
        # Runs once, after the next read and before it returns or fails.
        self.during_fetch: Callable[[], object] | None = None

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

    def close_issue(self, repo: str, number: int) -> None:
        del self._open[repo][number]

    def snapshot(self, repo: str) -> Snapshot:
        if repo in self.crashes:
            raise self.crashes[repo]
        failure = self.failure
        if failure is None and repo not in self._open:
            failure = f"Could not resolve to a Repository with the name '{repo}'."
        issues = tuple(self._open.get(repo, {}).values())
        hook, self.during_fetch = self.during_fetch, None
        if hook is not None:
            hook()
        if failure is not None:
            raise GitHubError(failure)
        return Snapshot(open_issues=issues)
