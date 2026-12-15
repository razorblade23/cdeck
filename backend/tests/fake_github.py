from collections.abc import Callable, Collection, Sequence
from dataclasses import asdict, fields, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from cdeck.github import (
    ClosedIssue,
    Comment,
    Comments,
    GitHubError,
    GitHubFeatureUnavailable,
    Issue,
    IssueLinks,
    MergedPullRequest,
    Snapshot,
    SubIssue,
)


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
        self._closed: dict[str, dict[int, ClosedIssue]] = {}
        # Each Issue's Comments, each with whether it is hidden.
        self._comments: dict[tuple[str, int], list[tuple[Comment, bool]]] = {}
        # The Issues whose Comments have been asked for, as (repo, number), in order.
        self.comment_reads: list[tuple[str, int]] = []
        # The time limit each of those reads was given, in the same order.
        self.comment_time_limits: list[float | None] = []
        # Set to make every read fail with this message.
        self.failure: str | None = None
        # Set to make only snapshots, which Syncs read, fail with this message.
        self.snapshot_failure: str | None = None
        # Reading one of these repos raises the given exception, adapter error or not.
        self.crashes: dict[str, Exception] = {}
        # Runs once, after the next read and before it returns or fails.
        self.during_fetch: Callable[[], object] | None = None
        # Runs once, when the text of an open Issue in the next answer is first read, which a
        # Sync or link does while writing it to a Task.
        self.during_write: Callable[[], object] | None = None
        # Labels a repo has beyond those on its Issues.
        self._labels: dict[str, set[str]] = {}
        # Every write made, in order: ("add_labels" | "remove_labels", repo, number, labels),
        # ("post_comment", repo, number, body), ("create_issue", repo, number, title, body) or
        # ("add_sub_issue", repo, parent, child) or ("add_blocked_by", repo, number, blocker).
        self.writes: list[tuple] = []
        # The Sub-issues of each Issue, as the numbers in the order they were added.
        self._sub_issues: dict[tuple[str, int], list[int]] = {}
        # Set to make creating the Issue after this many have been created fail.
        self.creation_failure_after: int | None = None
        self._created = 0
        # The Issues that block each Issue, as the numbers in the order they were added.
        self._blockers: dict[tuple[str, int], list[int]] = {}
        # Set to make adding the blocking link after this many have been added fail.
        self.blocking_failure_after: int | None = None
        self._blocked = 0
        # Features the repos lack: "sub-issues" and "dependencies".
        self.unavailable: set[str] = set()
        # The open Pull requests, as the URL of each by (repo, branch).
        self._pull_requests: dict[tuple[str, str], str] = {}
        # The Issues whose links were asked for, one list for each call, as (repo, numbers).
        self.link_reads: list[tuple[str, tuple[int, ...]]] = []
        # Set to make reading links, and nothing else, fail with this message.
        self.links_failure: str | None = None
        # The merged Pull requests by (repo, branch), in the order they were merged.
        self._merged: dict[tuple[str, str], list[MergedPullRequest]] = {}
        # Each read of merged Pull requests, as (repo, branches), one for each call.
        self.merged_reads: list[tuple[str, tuple[str, ...]]] = []
        # Set to make reading merged Pull requests, and nothing else, fail with this message.
        self.merged_failure: str | None = None
        # Set to make creating a Pull request fail with this message.
        self.pull_request_failure: str | None = None

    def add_repo(self, repo: str) -> None:
        """Have the repo exist, with no Issues yet."""
        self._open.setdefault(repo, {})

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
        self._labels.setdefault(repo, set()).update(labels)  # a label outlives its use

    def edit_issue(self, repo: str, number: int, **changes: Any) -> None:
        """Edit an Issue, open or closed."""
        issues = self._open if number in self._open[repo] else self._closed
        issues[repo][number] = replace(issues[repo][number], **changes)

    def close_issue(
        self,
        repo: str,
        number: int,
        reason: str | None = "completed",
        closed_at: datetime | None = None,
    ) -> None:
        closed = ClosedIssue(
            **asdict(self._open[repo].pop(number)),
            reason=reason,
            closed_at=closed_at or datetime.now(UTC),
        )
        self._closed.setdefault(repo, {})[number] = closed

    def reopen_issue(self, repo: str, number: int) -> None:
        closed = self._closed[repo].pop(number)
        content = {field.name: getattr(closed, field.name) for field in fields(Issue)}
        self._open[repo][number] = Issue(**content)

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

    def comment(
        self,
        repo: str,
        number: int,
        body: str = "a comment",
        author: str | None = "octocat",
        created_at: datetime | None = None,
        hidden: bool = False,
    ) -> None:
        """Add a Comment to an Issue; unless given a time, an hour after the one before."""
        comments = self._comments.setdefault((repo, number), [])
        created_at = created_at or datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=len(comments))
        comments.append((Comment(author, created_at, body), hidden))

    def comments(self, repo: str, number: int, time_limit: float | None = None) -> Comments:
        self.comment_reads.append((repo, number))
        self.comment_time_limits.append(time_limit)
        if repo in self.crashes:
            raise self.crashes[repo]
        hook, self.during_fetch = self.during_fetch, None
        if hook is not None:
            hook()
        if self.failure is not None:
            raise GitHubError(self.failure)
        if number not in self._open.get(repo, {}) and number not in self._closed.get(repo, {}):
            raise GitHubError(f"#{number} is not an Issue in {repo}.")
        found = sorted(self._comments.get((repo, number), []), key=lambda c: c[0].created_at)
        visible = tuple(comment for comment, hidden in found if not hidden)
        return Comments(visible, len(found) - len(visible))

    def snapshot(self, repo: str, tracked: Collection[int]) -> Snapshot:
        if repo in self.crashes:
            raise self.crashes[repo]
        # GitHub ignores capitalisation in a repo's name.
        names = {name.casefold(): name for name in self._open}
        repo = names.get(repo.casefold(), repo)
        failure = self.snapshot_failure or self.failure
        if failure is None and repo not in self._open:
            failure = f"Could not resolve to a Repository with the name '{repo}'."
        open_issues = self._open.get(repo, {})
        closed = self._closed.get(repo, {})
        missing = set(tracked) - open_issues.keys()
        snapshot = Snapshot(
            open_issues=tuple(open_issues.values()),
            closed=tuple(closed[number] for number in sorted(missing & closed.keys())),
            gone=frozenset(missing - closed.keys()),
        )
        hook, self.during_fetch = self.during_fetch, None
        if hook is not None:
            hook()
        if failure is not None:
            raise GitHubError(failure)
        return self._watched(snapshot)

    def issue_links(self, repo: str, numbers: Collection[int]) -> dict[int, IssueLinks]:
        self.link_reads.append((repo, tuple(sorted(numbers))))
        self._fail_if_asked(repo)
        if self.links_failure is not None:
            raise GitHubError(self.links_failure)
        found: dict[int, IssueLinks] = {}
        for number in numbers:
            if number not in self._open.get(repo, {}) and number not in self._closed.get(repo, {}):
                continue
            parent = next(
                (
                    p
                    for (r, p), children in self._sub_issues.items()
                    if r == repo and number in children
                ),
                None,
            )
            blockers = self._blockers.get((repo, number), [])
            found[number] = IssueLinks(
                None if "sub-issues" in self.unavailable else parent,
                () if "dependencies" in self.unavailable else tuple(blockers),
            )
        return found

    def link_sub_issue(self, repo: str, parent: int, child: int) -> None:
        """Make `child` a Sub-issue of `parent` on GitHub, as a person does there."""
        self._sub_issues.setdefault((repo, parent), []).append(child)

    def link_blocker(self, repo: str, number: int, blocker: int) -> None:
        """Make `blocker` block `number` on GitHub, as a person does there."""
        self._blockers.setdefault((repo, number), []).append(blocker)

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

    # --- writes, which only an Issue step makes ---------------------------------------------

    def define_labels(self, repo: str, *names: str) -> None:
        """Give the repo labels that no Issue need carry."""
        self._labels.setdefault(repo, set()).update(names)

    def repo_labels(self, repo: str) -> frozenset[str]:
        self._fail_if_asked(repo)
        on_issues = {
            label
            for issues in (self._open.get(repo, {}), self._closed.get(repo, {}))
            for issue in issues.values()
            for label in issue.labels
        }
        return frozenset(on_issues | self._labels.get(repo, set()))

    def add_labels(self, repo: str, number: int, labels: Sequence[str]) -> None:
        self._fail_if_asked(repo)
        self.writes.append(("add_labels", repo, number, tuple(labels)))
        current = self._issue(repo, number).labels
        self.edit_issue(repo, number, labels=(*current, *(x for x in labels if x not in current)))

    def remove_labels(self, repo: str, number: int, labels: Sequence[str]) -> None:
        self._fail_if_asked(repo)
        self.writes.append(("remove_labels", repo, number, tuple(labels)))
        kept = tuple(x for x in self._issue(repo, number).labels if x not in labels)
        self.edit_issue(repo, number, labels=kept)

    def post_comment(self, repo: str, number: int, body: str) -> None:
        self._fail_if_asked(repo)
        self._issue(repo, number)
        self.writes.append(("post_comment", repo, number, body))
        self.comment(repo, number, body, author="me")

    def create_issue(self, repo: str, title: str, body: str) -> int:
        self._fail_if_asked(repo)
        if self.creation_failure_after is not None and self._created >= self.creation_failure_after:
            raise GitHubError("GitHub could not create the Issue.")
        numbers = [*self._open.get(repo, {}), *self._closed.get(repo, {})]
        number = max(numbers, default=0) + 1
        self.open_issue(repo, number, title, body)
        self._created += 1
        self.writes.append(("create_issue", repo, number, title, body))
        return number

    def add_sub_issue(self, repo: str, parent: int, child: int) -> None:
        self._fail_if_asked(repo)
        self._issue(repo, parent)
        self._issue(repo, child)
        self.writes.append(("add_sub_issue", repo, parent, child))
        self._sub_issues.setdefault((repo, parent), []).append(child)

    def sub_issues(self, repo: str, parent: int) -> list[SubIssue]:
        self._fail_if_asked(repo)
        if "sub-issues" in self.unavailable:
            raise GitHubFeatureUnavailable("sub-issues", "The repo does not support sub-issues.")
        self._issue(repo, parent)
        return [SubIssue(n, self._issue(repo, n).body) for n in self.sub_issues_of(repo, parent)]

    def blocked_by(self, repo: str, number: int) -> list[int]:
        self._fail_if_asked(repo)
        if "dependencies" in self.unavailable:
            raise GitHubFeatureUnavailable(
                "issue dependencies", "The repo does not support issue dependencies."
            )
        self._issue(repo, number)
        return list(self._blockers.get((repo, number), []))

    def add_blocked_by(self, repo: str, number: int, blocker: int) -> None:
        self._fail_if_asked(repo)
        self._issue(repo, number)
        self._issue(repo, blocker)
        if self.blocking_failure_after is not None and (
            self._blocked >= self.blocking_failure_after
        ):
            raise GitHubError("GitHub could not add the blocking link.")
        self._blocked += 1
        self.writes.append(("add_blocked_by", repo, number, blocker))
        self._blockers.setdefault((repo, number), []).append(blocker)

    def sub_issues_of(self, repo: str, parent: int) -> list[int]:
        return list(self._sub_issues.get((repo, parent), []))

    def body_of(self, repo: str, number: int) -> str:
        return self._issue(repo, number).body

    def title_of(self, repo: str, number: int) -> str:
        return self._issue(repo, number).title

    def open_pull_request_on(self, repo: str, branch: str, number: int = 900) -> str:
        """Have a Pull request from the branch be open, as one made by hand is."""
        url = f"https://github.com/{repo}/pull/{number}"
        self._pull_requests[repo, branch] = url
        return url

    def merge_pull_request(
        self,
        repo: str,
        branch: str,
        number: int,
        created_at: datetime | None = None,
        merged_at: datetime | None = None,
        head_repo: str | None = ...,  # type: ignore[assignment]
    ) -> str:
        """Have a Pull request from the branch be merged: opened `created_at`, merged `merged_at`
        (an hour later), from `head_repo` (the repo itself unless given, None for a deleted fork).
        """
        opened = created_at or datetime.now(UTC)
        pull = MergedPullRequest(
            f"https://github.com/{repo}/pull/{number}",
            opened,
            merged_at or opened + timedelta(hours=1),
            repo if head_repo is ... else head_repo,
        )
        self._merged.setdefault((repo, branch), []).append(pull)
        return pull.url

    def merged_pull_requests(
        self, repo: str, branches: Collection[str]
    ) -> dict[str, tuple[MergedPullRequest, ...]]:
        self.merged_reads.append((repo, tuple(sorted(branches))))
        self._fail_if_asked(repo)
        if self.merged_failure is not None:
            raise GitHubError(self.merged_failure)
        found = {}
        for branch in branches:
            if pulls := self._merged.get((repo, branch)):
                found[branch] = tuple(reversed(pulls))
        return found

    def close_pull_request(self, repo: str, branch: str) -> None:
        del self._pull_requests[repo, branch]

    def open_pull_request(self, repo: str, branch: str) -> str | None:
        self._fail_if_asked(repo)
        return self._pull_requests.get((repo, branch))

    def create_draft_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        self._fail_if_asked(repo)
        if self.pull_request_failure is not None:
            raise GitHubError(self.pull_request_failure)
        self.writes.append(("create_draft_pull_request", repo, branch, title, body))
        return self.open_pull_request_on(repo, branch, 900 + len(self.writes))

    def _issue(self, repo: str, number: int) -> Issue:
        found = self._open.get(repo, {}).get(number) or self._closed.get(repo, {}).get(number)
        if found is None:
            raise GitHubError(f"#{number} is not an Issue in {repo}.")
        return found

    def _fail_if_asked(self, repo: str) -> None:
        if repo in self.crashes:
            raise self.crashes[repo]
        if self.failure is not None:
            raise GitHubError(self.failure)

    def is_open(self, repo: str, number: int) -> bool:
        return number in self._open.get(repo, {})

    def labels_of(self, repo: str, number: int) -> tuple[str, ...]:
        return self._issue(repo, number).labels
