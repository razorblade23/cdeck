import threading
from collections.abc import Callable, Collection
from dataclasses import asdict, fields, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from cdeck.github import (
    Checks,
    ClosedIssue,
    Comment,
    Comments,
    GitHubError,
    Issue,
    IssueLinks,
    MergedPullRequest,
    OpenPullRequest,
    Snapshot,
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


class Hold:
    """Keeps reads waiting until it is released."""

    TIME_LIMIT_SECONDS = 20

    def __init__(self) -> None:
        self.reached = threading.Event()  # set once a read is waiting here
        self._released = threading.Event()

    def release(self) -> None:
        """Let the reads that wait go on, and those that come later."""
        self._released.set()

    def wait(self) -> None:
        self.reached.set()
        if not self._released.wait(self.TIME_LIMIT_SECONDS):
            raise AssertionError("A held read of GitHub was never released.")


# The head of a Pull request given none: the one the branch was last pushed at is shown.
NO_HEAD = "0" * 40


class FakeGitHub:
    """An in-memory GitHub. A test changes it, then syncs over HTTP.

    The reads that assessing a merge asks at once may be called from several threads: they only
    read what a test set up, and record their calls with `list.append`, which is atomic.
    """

    def __init__(self) -> None:
        # Where a branch was last pushed: GitHub shows its Pull request there.
        self.pushed_head: Callable[[str], str | None] = lambda branch: None
        self._open: dict[str, dict[int, Issue]] = {}
        self._closed: dict[str, dict[int, ClosedIssue]] = {}
        # Each Issue's Comments, each with whether it is hidden.
        self._comments: dict[tuple[str, int], list[tuple[Comment, bool]]] = {}
        # The Issues whose Comments have been asked for, as (repo, number), in order.
        self.comment_reads: list[tuple[str, int]] = []
        # The time limit each of those reads was given, in the same order.
        self.comment_time_limits: list[float | None] = []
        # The Issues read one by one, and the repos whose open Issues were all read, each with
        # the tracked numbers, in order.
        self.issue_reads: list[tuple[str, int]] = []
        self.snapshot_reads: list[tuple[str, tuple[int, ...]]] = []
        self._issue_holds: dict[int | None, Hold] = {}  # by number; None holds every one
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
        # Every write made, in order: ("post_comment", repo, number, body),
        # ("create_issue", repo, number, title, body) or ("create_draft_pull_request", ...).
        self.writes: list[tuple] = []
        # The Sub-issues of each Issue, as the numbers in the order they were added.
        self._sub_issues: dict[tuple[str, int], list[int]] = {}
        # The Issues that block each Issue, as the numbers in the order they were added.
        self._blockers: dict[tuple[str, int], list[int]] = {}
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
        # Set to make creating the Issue after this many have been created fail.
        self.creation_failure_after: int | None = None
        self._created = 0
        # Set to make creating a Pull request fail with this message.
        self.pull_request_failure: str | None = None
        # What each open Pull request is, by (repo, branch): whether it is a draft, the branch it
        # merges into (None: the default branch) and the branch's tip as GitHub has it.
        self._pull_details: dict[tuple[str, str], OpenPullRequest] = {}
        # The default branch of each repo; one left out has `main`.
        self.default_branches: dict[str, str] = {}
        # The merge methods each repo allows; one left out allows all three.
        self.allowed_methods: dict[str, tuple[str, ...]] = {}
        # Set to make reading the allowed methods fail with this message.
        self.methods_failure: str | None = None
        # The checks of each commit, by (repo, commit); a commit left out has none.
        self._checks: dict[tuple[str, str], Checks] = {}
        # Set to make reading checks fail with this message.
        self.checks_failure: str | None = None
        # The log of a failed Actions job, by (repo, job); a job left out has none to read.
        self._job_logs: dict[tuple[str, str], str] = {}
        # Set to make reading a job's log fail with this message.
        self.job_log_failure: str | None = None
        # Each read of a job's log, as (repo, job).
        self.job_log_reads: list[tuple[str, str]] = []
        # Each read of checks, as (repo, commit), one for each call.
        self.check_reads: list[tuple[str, str]] = []
        # Set to make marking as ready, and merging, fail with this message.
        self.ready_failure: str | None = None
        self.merge_failure: str | None = None
        # Set to have a merge be made on GitHub and then fail as if its answer was lost.
        self.merge_answer_lost = False
        # Set for a merge that GitHub takes but does not make (a merge queue, auto-merge): the
        # call succeeds, and the Pull request stays open.
        self.merge_is_queued = False
        # Runs once, after a merge was made and before it answers.
        self.after_merge: Callable[[], object] | None = None
        # The tip of a branch as GitHub has it, by (repo, branch); GitHub refuses a merge that
        # expects another. A branch left out is taken to be at the head the merge expects.
        self.branch_tips: dict[tuple[str, str], str] = {}
        self._merge_numbers = 0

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
        author: str | None = "octocat",
    ) -> None:
        url = f"https://github.com/{repo}/issues/{number}"
        issue = Issue(number, title, body, labels, url, author=author)
        self._open.setdefault(repo, {})[number] = issue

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
            self.open_issue(new_name, number, issue.title, issue.body, issue.labels, issue.author)

    def comment(
        self,
        repo: str,
        number: int,
        body: str = "a comment",
        author: str | None = "octocat",
        created_at: datetime | None = None,
        hidden: bool = False,
        edited_at: datetime | None = None,
    ) -> None:
        """Add a Comment to an Issue; unless given a time, an hour after the one before."""
        comments = self._comments.setdefault((repo, number), [])
        created_at = created_at or datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=len(comments))
        comments.append((Comment(author, created_at, body, edited_at), hidden))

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

    def hold_issue_reads(self, number: int | None = None) -> Hold:
        """Keep every read of one Issue from now on waiting until the Hold is released, or only
        those of the Issue with this number. What it then answers is what GitHub is like by then.
        """
        self._issue_holds[number] = Hold()
        return self._issue_holds[number]

    def issue(self, repo: str, number: int) -> Issue | None:
        self.issue_reads.append((repo, number))
        for hold in (self._issue_holds.get(number), self._issue_holds.get(None)):
            if hold is not None:
                hold.wait()
        if repo in self.crashes:
            raise self.crashes[repo]
        repo = self._named(repo)
        found = self._open.get(repo, {}).get(number) or self._closed.get(repo, {}).get(number)
        failure = self.failure
        if failure is None and repo not in self._open:
            failure = f"Could not resolve to a Repository with the name '{repo}'."
        hook, self.during_fetch = self.during_fetch, None
        if hook is not None:
            hook()
        if failure is not None:
            raise GitHubError(failure)
        return found

    def _named(self, repo: str) -> str:
        """The repo's name as it is kept here: GitHub ignores capitalisation in it."""
        names = {name.casefold(): name for name in self._open}
        return names.get(repo.casefold(), repo)

    def snapshot(self, repo: str, tracked: Collection[int]) -> Snapshot:
        self.snapshot_reads.append((repo, tuple(sorted(tracked))))
        if repo in self.crashes:
            raise self.crashes[repo]
        repo = self._named(repo)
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

    # --- writes ---------------------------------------------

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

    def sub_issues_of(self, repo: str, parent: int) -> list[int]:
        return list(self._sub_issues.get((repo, parent), []))

    def body_of(self, repo: str, number: int) -> str:
        return self._issue(repo, number).body

    def title_of(self, repo: str, number: int) -> str:
        return self._issue(repo, number).title

    def open_pull_request_on(
        self,
        repo: str,
        branch: str,
        number: int = 900,
        *,
        draft: bool = False,
        base: str | None = None,
        head: str = NO_HEAD,
    ) -> str:
        """Have a Pull request from the branch be open, as one made by hand is: a draft if asked,
        into `base` (the default branch unless given), with the branch at `head`, or where it was
        last pushed.
        """
        url = f"https://github.com/{repo}/pull/{number}"
        self._pull_requests[repo, branch] = url
        self._pull_details[repo, branch] = OpenPullRequest(
            url, draft, base or self.default_branch_of(repo), head
        )
        return url

    def default_branch_of(self, repo: str) -> str:
        return self.default_branches.get(repo, "main")

    def set_checks(self, repo: str, commit: str, checks: Checks) -> None:
        self._checks[repo, commit] = checks

    def set_job_log(self, repo: str, job: str, log: str) -> None:
        self._job_logs[repo, job] = log

    def is_draft(self, repo: str, branch: str) -> bool:
        return self._pull_details[repo, branch].draft

    def pull_request(self, repo: str, branch: str) -> OpenPullRequest | None:
        self._fail_if_asked(repo)
        found = self._pull_details.get((repo, branch))
        if found is None or found.head_commit != NO_HEAD:
            return found
        return replace(found, head_commit=self.pushed_head(branch) or NO_HEAD)

    def default_branch(self, repo: str) -> str:
        self._fail_if_asked(repo)
        return self.default_branch_of(repo)

    def allowed_merge_methods(self, repo: str) -> tuple[str, ...]:
        self._fail_if_asked(repo)
        if self.methods_failure is not None:
            raise GitHubError(self.methods_failure)
        return self.allowed_methods.get(repo, ("merge", "squash", "rebase"))

    def checks(self, repo: str, commit: str) -> Checks:
        self.check_reads.append((repo, commit))
        self._fail_if_asked(repo)
        if self.checks_failure is not None:
            raise GitHubError(self.checks_failure)
        return self._checks.get((repo, commit), Checks("none"))

    def job_log(self, repo: str, job: str) -> str:
        self.job_log_reads.append((repo, job))
        if self.job_log_failure is not None:
            raise GitHubError(self.job_log_failure)
        if (repo, job) not in self._job_logs:
            raise GitHubError(f"no log for job {job} in {repo}")
        return self._job_logs[repo, job]

    def mark_ready(self, repo: str, url: str) -> None:
        self._fail_if_asked(repo)
        if self.ready_failure is not None:
            raise GitHubError(self.ready_failure)
        key, pull = self._open_at(repo, url)
        self._pull_details[key] = OpenPullRequest(pull.url, False, pull.base, pull.head_commit)
        self.writes.append(("mark_ready", repo, url))

    def merge_open_pull_request(self, repo: str, url: str, method: str, expected_head: str) -> None:
        self._fail_if_asked(repo)
        if self.merge_failure is not None:
            raise GitHubError(self.merge_failure)
        key, pull = self._open_at(repo, url)
        tip = self.branch_tips.get(key, expected_head)
        if tip != expected_head:
            raise GitHubError("Head branch was modified. Review and try the merge again.")
        if pull.draft:
            raise GitHubError("Pull request is still a draft")
        self.writes.append(("merge", repo, url, method, expected_head))
        if self.merge_is_queued:
            return
        self._merge_numbers += 1
        del self._pull_requests[key]
        del self._pull_details[key]
        self.merge_pull_request(
            repo,
            key[1],
            int(url.rsplit("/", 1)[1]),
            head_commit=expected_head,
            merge_commit=f"{self._merge_numbers:040x}",
            into_default=pull.base == self.default_branch_of(repo),
        )
        if self.after_merge is not None:
            self.after_merge()
        if self.merge_answer_lost:
            raise GitHubError("GitHub did not answer within 30 s.")

    def _open_at(self, repo: str, url: str) -> tuple[tuple[str, str], OpenPullRequest]:
        for key, pull in self._pull_details.items():
            if key[0] == repo and pull.url == url:
                return key, pull
        raise GitHubError(f"no open Pull request at {url}")

    def merge_pull_request(
        self,
        repo: str,
        branch: str,
        number: int,
        created_at: datetime | None = None,
        merged_at: datetime | None = None,
        head_repo: str | None = ...,  # type: ignore[assignment]
        head_commit: str | None = None,
        merge_commit: str | None = None,
        into_default: bool = True,
    ) -> str:
        """Have a Pull request from the branch be merged: opened `created_at`, merged `merged_at`
        (when opened), from `head_repo` (the repo itself unless given, None for a fork gone), with
        the branch at `head_commit` if given, into the default branch unless `into_default` is
        False.
        """
        opened = created_at or datetime.now(UTC)
        pull = MergedPullRequest(
            f"https://github.com/{repo}/pull/{number}",
            opened,
            merged_at or opened,
            repo if head_repo is ... else head_repo,
            head_commit,
            merge_commit,
            into_default,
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
        self._pull_details.pop((repo, branch), None)

    def open_pull_request(self, repo: str, branch: str) -> str | None:
        self._fail_if_asked(repo)
        return self._pull_requests.get((repo, branch))

    def create_draft_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        self._fail_if_asked(repo)
        if self.pull_request_failure is not None:
            raise GitHubError(self.pull_request_failure)
        self.writes.append(("create_draft_pull_request", repo, branch, title, body))
        return self.open_pull_request_on(repo, branch, 900 + len(self.writes), draft=True)

    def create_ready_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        self._fail_if_asked(repo)
        if self.pull_request_failure is not None:
            raise GitHubError(self.pull_request_failure)
        self.writes.append(("create_ready_pull_request", repo, branch, title, body))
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
