"""The GitHub adapter: the only code that talks to GitHub. It reads, and writes only a comment on
an Issue, which a Workflow's Issue step does (ADR-0010, ADR-0036), and what the user does by hand:
publishing a Task as an Issue and opening a draft Pull request (ADR-0020), and what the user allows
or asks: marking a Pull request ready and merging it (ADR-0042), by their press or by a Merge
step."""

import json
import logging
import os
import subprocess
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class GitHubError(Exception):
    """GitHub could not give a complete answer. The message is meant for the user."""


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    body: str
    labels: tuple[str, ...]  # names only
    url: str
    author: str | None = field(default=None, kw_only=True)  # the login; None for a deleted account


@dataclass(frozen=True)
class ClosedIssue(Issue):
    reason: str | None  # "completed", "not_planned", "duplicate", another GitHub value or none
    closed_at: datetime  # UTC


@dataclass(frozen=True)
class IssueLinks:
    """What GitHub holds of one Issue's own links: the Issue it is a Sub-issue of, and the Issues
    that block it. A repo without those features has none.
    """

    parent: int | None = None
    blocked_by: tuple[int, ...] = ()


@dataclass(frozen=True)
class MergedPullRequest:
    """A Pull request that was merged, as far as matching it to a Task needs."""

    url: str
    created_at: datetime  # UTC
    merged_at: datetime  # UTC
    head_repo: str | None  # `owner/name` the branch was in; None once that fork was deleted
    head_commit: str | None = None  # the branch's tip when it was merged, if GitHub still says
    merge_commit: str | None = None  # the oid of the commit the merge made in the base branch
    into_default: bool = True  # merged into the repo's default branch, not another one


@dataclass(frozen=True)
class OpenPullRequest:
    """An open Pull request, as far as merging it needs."""

    url: str
    draft: bool
    base: str  # the branch it merges into
    head_commit: str  # the branch's tip as GitHub has it


MERGE_METHODS = ("merge", "squash", "rebase")  # in the order a dialog offers them


@dataclass(frozen=True)
class FailedCheck:
    """One check that failed: its name, the page GitHub shows it on, and (for a GitHub Actions job)
    the step that failed. The page and the step are None where GitHub gives none. `job` is the id of
    the GitHub Actions job, None for a check from elsewhere; it says where to read a log, not what
    the check is, so two checks that differ in it only are equal.
    """

    name: str
    url: str | None = None
    step: str | None = None
    job: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Checks:
    """The state of the checks of one commit: none have appeared, some are still running, all
    passed, or one failed (which counts before one still running).
    """

    state: str  # "none", "running", "passed" or "failed"
    failed: tuple[FailedCheck, ...] = ()  # the checks that failed, in the order GitHub gives them
    running: bool = False  # for "failed": whether another check is still running
    none_succeeded: bool = False  # for "passed": every check was skipped or neutral

    @property
    def succeeded(self) -> bool:
        """Whether all passed and at least one of them really succeeded, so that something was
        tested.
        """
        return self.state == "passed" and not self.none_succeeded


@dataclass(frozen=True)
class Snapshot:
    """A repo's Issues at one moment: every open one, never pull requests, never truncated.

    Each tracked number that isn't among the open Issues is in `closed` or in `gone`.
    """

    open_issues: tuple[Issue, ...]
    closed: tuple[ClosedIssue, ...] = ()
    gone: frozenset[int] = frozenset()  # deleted, transferred, or not an Issue


@dataclass(frozen=True)
class Comment:
    author: str | None  # the login; None once the account has been deleted
    created_at: datetime  # UTC
    body: str
    edited_at: datetime | None = None  # UTC; when its text was last edited, None if never


@dataclass(frozen=True)
class Comments:
    """All of one Issue's Comments at one moment, never truncated."""

    visible: tuple[Comment, ...]  # oldest first
    hidden_count: int  # of those hidden (minimized) on GitHub, which are not in `visible`


class GitHub(Protocol):
    def issue(self, repo: str, number: int) -> Issue | None:
        """Read the one Issue `number` of the `owner/name` repo: a `ClosedIssue` if it is closed,
        any other `Issue` if it is open, and None if the number names no Issue (none there is, or
        a Pull request's).

        Raises GitHubError unless GitHub answered. A repo that can't be found is such a failure.
        """
        ...

    def snapshot(self, repo: str, tracked: Collection[int]) -> Snapshot:
        """Read the `owner/name` repo, accounting for every `tracked` Issue number.

        Raises GitHubError unless the snapshot is complete. A repo that can't be found is such a
        failure, never a set of gone Issues.
        """
        ...

    def issue_links(self, repo: str, numbers: Collection[int]) -> dict[int, IssueLinks]:
        """Read the parent and blockers of each of these Issues of the `owner/name` repo, a
        hundred to a request. A number that names no Issue is left out. Raises GitHubError unless
        every other number was read.
        """
        ...

    def comments(self, repo: str, number: int, time_limit: float | None = None) -> Comments:
        """Read the Comments of the Issue `number`, open or closed, in the `owner/name` repo.

        Raises GitHubError unless all of them were read. A number that names no Issue is such a
        failure too, and so is not having read them all within `time_limit` seconds, if given.
        """
        ...

    def post_comment(self, repo: str, number: int, body: str) -> None:
        """Add a Comment to the Issue, as the user `gh` is logged in as. Raises GitHubError if
        GitHub refuses.
        """
        ...

    def create_issue(self, repo: str, title: str, body: str) -> int:
        """Open a new Issue in the `owner/name` repo, as the user `gh` is logged in as, and return
        its number. Raises GitHubError if GitHub refuses.
        """
        ...

    def open_pull_request(self, repo: str, branch: str) -> str | None:
        """The URL of the open Pull request from the branch in the `owner/name` repo, or None if
        there is none. Raises GitHubError unless GitHub answered.
        """
        ...

    def merged_pull_requests(
        self, repo: str, branches: Collection[str]
    ) -> dict[str, tuple[MergedPullRequest, ...]]:
        """The Pull requests merged into the `owner/name` repo from each of these branch names,
        newest first and at most a few for each; a branch with none is left out. Reads only.
        Raises GitHubError unless every branch was read.
        """
        ...

    def create_draft_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        """Open a draft Pull request from the branch, which must be pushed, against the repo's
        default branch, as the user `gh` is logged in as; returns its URL. Raises GitHubError if
        GitHub refuses.
        """
        ...

    def pull_request(self, repo: str, branch: str) -> OpenPullRequest | None:
        """The open Pull request from the branch in the `owner/name` repo, with what merging it
        needs, or None if there is none. Raises GitHubError unless GitHub answered.
        """
        ...

    def default_branch(self, repo: str) -> str:
        """The name of the default branch of the `owner/name` repo. Raises GitHubError unless
        GitHub said.
        """
        ...

    def allowed_merge_methods(self, repo: str) -> tuple[str, ...]:
        """The merge methods (`merge`, `squash`, `rebase`) the repo allows, in that order.
        Raises GitHubError unless GitHub said.
        """
        ...

    def checks(self, repo: str, commit: str) -> Checks:
        """The state of the checks, and of the commit statuses, of the commit in the repo, as of
        now. Raises GitHubError unless GitHub answered, and for a commit it does not have.
        """
        ...

    def job_log(self, repo: str, job: str) -> str:
        """The log of the step that failed in the GitHub Actions job (`FailedCheck.job`) of the
        repo, as text; the whole log where no step is told apart. Raises GitHubError unless GitHub
        answered.
        """
        ...

    def create_ready_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        """As `create_draft_pull_request`, but ready for review."""
        ...

    def mark_ready(self, repo: str, url: str) -> None:
        """Mark the draft Pull request at the URL as ready for review. Raises GitHubError if
        GitHub refuses.
        """
        ...

    def merge_open_pull_request(self, repo: str, url: str, method: str, expected_head: str) -> None:
        """Merge the Pull request at the URL by `method` (`merge`, `squash` or `rebase`), telling
        GitHub which head commit it must have; if the head differs nothing is merged. It never
        uses administrator rights, never turns on auto-merge and never deletes the branch. Raises
        GitHubError if GitHub refuses, with GitHub's own reason. Success does not mean merged:
        where the repo has a merge queue or requires auto-merge, GitHub takes the request and
        merges later (or never), so the caller reads the Pull request back to see.
        """
        ...


PASSING_CONCLUSIONS = ("success", "neutral", "skipped")  # of a completed check run

TIMEOUT_SECONDS = 30  # per `gh` call, i.e. per page or batch of Issues, or page of Comments
BATCH_SIZE = 100  # tracked numbers looked up per call
NOT_UNDERSTOOD = "GitHub sent an answer cdeck does not understand."

ISSUE_FIELDS = (
    "number title body url author { login } labels(first: 100) { totalCount nodes { name } }"
)

OPEN_ISSUES_QUERY = f"""
query($owner: String!, $name: String!, $cursor: String) {{
  repository(owner: $owner, name: $name) {{
    hasIssuesEnabled
    issues(states: OPEN, first: 100, after: $cursor,
           orderBy: {{field: CREATED_AT, direction: ASC}}) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{ {ISSUE_FIELDS} }}
    }}
  }}
}}
"""


def _tracked_issues_query(aliases: dict[str, int]) -> str:
    lookups = "\n".join(
        f"{alias}: issue(number: {number:d}) {{ {ISSUE_FIELDS} state stateReason closedAt }}"
        for alias, number in aliases.items()
    )
    return f"""
query($owner: String!, $name: String!) {{
  repository(owner: $owner, name: $name) {{
    hasIssuesEnabled
    {lookups}
  }}
}}
"""


def _links_query(aliases: dict[str, int]) -> str:
    lookups = "\n".join(
        f"{alias}: issue(number: {number:d}) {{ parent {{ number }} "
        f"blockedBy(first: 100) {{ totalCount nodes {{ number }} }} }}"
        for alias, number in aliases.items()
    )
    return f"""
query($owner: String!, $name: String!) {{
  repository(owner: $owner, name: $name) {{
    hasIssuesEnabled
    {lookups}
  }}
}}
"""


MERGED_PER_BRANCH = 5
BRANCHES_PER_CALL = 50


def _merged_query(aliases: dict[str, str]) -> str:
    lookups = "\n".join(
        f"{alias}: pullRequests(headRefName: {json.dumps(branch)}, states: MERGED, "
        f"first: {MERGED_PER_BRANCH}, orderBy: {{field: CREATED_AT, direction: DESC}}) "
        "{ nodes { url createdAt mergedAt headRefOid baseRefName mergeCommit { oid } "
        "headRepository { nameWithOwner } } }"
        for alias, branch in aliases.items()
    )
    return f"""
query($owner: String!, $name: String!) {{
  repository(owner: $owner, name: $name) {{
    hasIssuesEnabled
    defaultBranchRef {{ name }}
    {lookups}
  }}
}}
"""


def _comments_query(number: int) -> str:
    return f"""
query($owner: String!, $name: String!, $cursor: String) {{
  repository(owner: $owner, name: $name) {{
    hasIssuesEnabled
    issue(number: {number:d}) {{
      comments(first: 100, after: $cursor) {{
        totalCount
        pageInfo {{ hasNextPage endCursor }}
        nodes {{ author {{ login }} createdAt lastEditedAt body isMinimized }}
      }}
    }}
  }}
}}
"""


@dataclass(frozen=True)
class _Deadline:
    """When a read of several calls must be over."""

    at: float  # on the monotonic clock
    time_limit: float  # in seconds, as the whole read was given, for the user


class GhCli:
    """Reads GitHub through the `gh` CLI and its existing login; cdeck holds no credentials."""

    def issue(self, repo: str, number: int) -> Issue | None:
        try:
            repository = self._query_repository(
                repo, _tracked_issues_query({"issue": number}), ("issue",)
            )
            node = repository["issue"]
            return None if node is None else _parse_issue_of_any_state(node)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def snapshot(self, repo: str, tracked: Collection[int]) -> Snapshot:
        try:
            issues = self._open_issues(repo)
            closed: list[ClosedIssue] = []
            gone: set[int] = set()
            missing = sorted(set(tracked) - issues.keys())
            for start in range(0, len(missing), BATCH_SIZE):
                batch = {f"i{number}": number for number in missing[start : start + BATCH_SIZE]}
                repository = self._query_repository(
                    repo, _tracked_issues_query(batch), batch.keys()
                )
                for alias, number in batch.items():
                    node = repository[alias]
                    if node is None:
                        gone.add(number)
                        continue
                    found = _parse_issue_of_any_state(node)
                    if isinstance(found, ClosedIssue):
                        closed.append(found)
                    else:  # reopened while the pages were read
                        issues[number] = found
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        return Snapshot(tuple(issues.values()), tuple(closed), frozenset(gone))

    def issue_links(self, repo: str, numbers: Collection[int]) -> dict[int, IssueLinks]:
        found: dict[int, IssueLinks] = {}
        ordered = sorted(set(numbers))
        try:
            for start in range(0, len(ordered), BATCH_SIZE):
                batch = {f"i{number}": number for number in ordered[start : start + BATCH_SIZE]}
                repository = self._query_repository(repo, _links_query(batch), batch.keys())
                for alias, number in batch.items():
                    if repository[alias] is not None:
                        found[number] = _parse_links(number, repository[alias])
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        return found

    def comments(self, repo: str, number: int, time_limit: float | None = None) -> Comments:
        deadline = None
        if time_limit is not None:
            deadline = _Deadline(time.monotonic() + time_limit, time_limit)

        def read_page(cursor: str | None) -> dict[str, Any]:
            repository = self._query_repository(
                repo, _comments_query(number), ("issue",), cursor=cursor, deadline=deadline
            )
            if repository["issue"] is None:
                raise GitHubError(f"#{number} is not an Issue in {repo}.")
            return repository["issue"]["comments"]

        try:
            nodes: list[dict[str, Any]] = []
            for page in _pages(read_page, "Comments"):
                nodes += page["nodes"]
            if page["totalCount"] > len(nodes):
                raise GitHubError(f"GitHub did not send all the Comments of Issue #{number}.")
            visible = [_parse_comment(node) for node in nodes if not node["isMinimized"]]
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        visible.sort(key=lambda comment: comment.created_at)
        return Comments(tuple(visible), len(nodes) - len(visible))

    def post_comment(self, repo: str, number: int, body: str) -> None:
        self._rest("POST", f"repos/{repo}/issues/{number:d}/comments", ["-f", f"body={body}"])

    def create_issue(self, repo: str, title: str, body: str) -> int:
        created = self._rest(
            "POST", f"repos/{repo}/issues", ["-f", f"title={title}", "-f", f"body={body}"]
        )
        try:
            return int(created["number"])
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def open_pull_request(self, repo: str, branch: str) -> str | None:
        output = self._gh(
            ["pr", "list", "--repo", repo, "--head", branch, "--state", "open"]
            + ["--json", "url", "--limit", "1"]
        )
        try:
            found = json.loads(output)
            return found[0]["url"] if found else None
        except (ValueError, TypeError, KeyError, IndexError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def merged_pull_requests(
        self, repo: str, branches: Collection[str]
    ) -> dict[str, tuple[MergedPullRequest, ...]]:
        found: dict[str, tuple[MergedPullRequest, ...]] = {}
        ordered = sorted(set(branches))
        try:
            for start in range(0, len(ordered), BRANCHES_PER_CALL):
                batch = {
                    f"b{start + i}": branch
                    for i, branch in enumerate(ordered[start : start + BRANCHES_PER_CALL])
                }
                repository = self._query_repository(repo, _merged_query(batch))
                for alias, branch in batch.items():
                    default = (repository.get("defaultBranchRef") or {}).get("name")
                    merged = tuple(
                        _parse_merged(node, default) for node in repository[alias]["nodes"]
                    )
                    if merged:
                        found[branch] = merged
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        return found

    def create_draft_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        return self._create_pull_request(repo, branch, title, body, ["--draft"])

    def create_ready_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        return self._create_pull_request(repo, branch, title, body, [])

    def _create_pull_request(
        self, repo: str, branch: str, title: str, body: str, extra: list[str]
    ) -> str:
        default = self.default_branch(repo)
        output = self._gh(
            ["pr", "create", "--repo", repo, "--head", branch, "--base", default, *extra]
            + ["--title", title, "--body", body]
        )
        # gh prints the new Pull request's URL last.
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if not lines or not lines[-1].startswith("https://"):
            raise GitHubError(NOT_UNDERSTOOD)
        return lines[-1]

    def pull_request(self, repo: str, branch: str) -> OpenPullRequest | None:
        output = self._gh(
            ["pr", "list", "--repo", repo, "--head", branch, "--state", "open"]
            + ["--json", "url,isDraft,baseRefName,headRefOid", "--limit", "1"]
        )
        try:
            found = json.loads(output)
            if not found:
                return None
            pull = found[0]
            return OpenPullRequest(
                str(pull["url"]),
                bool(pull["isDraft"]),
                str(pull["baseRefName"]),
                str(pull["headRefOid"]),
            )
        except (ValueError, TypeError, KeyError, IndexError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def default_branch(self, repo: str) -> str:
        output = self._gh(
            ["repo", "view", repo, "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name"]
        ).strip()
        if not output:
            raise GitHubError(f"GitHub did not say which branch is the default of {repo}.")
        return output

    def allowed_merge_methods(self, repo: str) -> tuple[str, ...]:
        fields = "mergeCommitAllowed,squashMergeAllowed,rebaseMergeAllowed"
        output = self._gh(["repo", "view", repo, "--json", fields])
        try:
            allowed = json.loads(output)
            return tuple(
                method
                for method, key in zip(MERGE_METHODS, fields.split(","), strict=True)
                if allowed[key] is True
            )
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def checks(self, repo: str, commit: str) -> Checks:
        # The three are asked at once, and a failure is raised in the order they are listed.
        kinds = ("check-runs", "status", "check-suites")
        with ThreadPoolExecutor(max_workers=len(kinds), thread_name_prefix="cdeck-checks") as pool:
            asked = [
                pool.submit(
                    self._rest,
                    "GET",
                    f"repos/{repo}/commits/{commit}/{kind}",
                    ["-F", "per_page=100"],
                )
                for kind in kinds
            ]
            runs, statuses, suites = (answer.result() for answer in asked)
        try:
            if suites["total_count"] > len(suites["check_suites"]):
                raise GitHubError("GitHub did not send all the checks of the commit.")
            if runs["total_count"] > len(runs["check_runs"]):
                raise GitHubError("GitHub did not send all the checks of the commit.")
            if statuses["total_count"] > len(statuses["statuses"]):
                raise GitHubError("GitHub did not send all the statuses of the commit.")
            failed: list[FailedCheck] = []
            actions_jobs: dict[int, str] = {}  # index in `failed` -> the Actions job id
            running = 0
            total = 0
            succeeded = 0
            for run in runs["check_runs"]:
                total += 1
                succeeded += run["status"] == "completed" and run["conclusion"] == "success"
                if run["status"] != "completed":
                    running += 1
                elif run["conclusion"] not in PASSING_CONCLUSIONS:
                    url = run.get("html_url") or run.get("details_url")
                    job = None
                    if (run.get("app") or {}).get("slug") == "github-actions":
                        job = str(run["id"])
                        actions_jobs[len(failed)] = job
                    failed.append(FailedCheck(str(run["name"]), str(url) if url else None, job=job))
            for status in statuses["statuses"]:
                total += 1
                succeeded += status["state"] == "success"
                if status["state"] == "pending":
                    running += 1
                elif status["state"] != "success":
                    target = status.get("target_url")
                    failed.append(
                        FailedCheck(str(status["context"]), str(target) if target else None)
                    )
            # A job that waits for another is no check until that one ended, when every check there
            # is has passed, but its suite is unfinished. An app that checks nothing leaves an
            # empty suite queued for good, which counts for nothing.
            running += sum(
                suite["status"] != "completed" and suite["latest_check_runs_count"] > 0
                for suite in suites["check_suites"]
            )
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        if failed:
            for index, job in actions_jobs.items():
                step = self._failed_step(repo, job)
                if step:
                    failed[index] = replace(failed[index], step=step)
            return Checks("failed", tuple(failed), running=bool(running))
        if running:
            return Checks("running")
        if not total:
            return Checks("none")
        return Checks("passed", none_succeeded=not succeeded)

    def job_log(self, repo: str, job: str) -> str:
        text = self._gh_api("GET", f"repos/{repo}/actions/jobs/{job}/logs")
        return _failing_step_log(text)

    def _failed_step(self, repo: str, job: str) -> str | None:
        """The name of the step of a GitHub Actions job that failed, or None when it can't be read:
        the step is detail, so a failure to read it is never a failure of the checks.
        """
        try:
            answer = self._rest("GET", f"repos/{repo}/actions/jobs/{job}")
            steps = [step for step in answer["steps"] if isinstance(step, dict)]
            for conclusions in (("failure",), ("cancelled", "timed_out")):
                for step in steps:
                    if step.get("conclusion") in conclusions and step.get("name"):
                        return str(step["name"])
        except (GitHubError, ValueError, TypeError, KeyError, AttributeError) as error:
            logger.warning("Could not read the failing step of job %s in %s: %s", job, repo, error)
        return None

    def mark_ready(self, repo: str, url: str) -> None:
        self._gh(["pr", "ready", url, "--repo", repo])

    def merge_open_pull_request(self, repo: str, url: str, method: str, expected_head: str) -> None:
        if method not in MERGE_METHODS:
            raise GitHubError(f"{method!r} is not a merge method.")
        # Never `--admin`, `--auto` or `--delete-branch` (ADR-0042).
        self._gh(
            ["pr", "merge", url, "--repo", repo, f"--{method}"]
            + ["--match-head-commit", expected_head]
        )

    def _rest(
        self, method: str, path: str, options: Sequence[str] = (), ignore: str | None = None
    ) -> Any:
        """Call GitHub's REST API through `gh` and return the JSON it answers, if it does. A failure
        whose message holds `ignore` (a status such as 404) is no failure.
        """
        stdout = self._gh_api(method, path, options, ignore)
        try:
            return json.loads(stdout) if stdout.strip() else None
        except ValueError as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def _gh_api(
        self, method: str, path: str, options: Sequence[str] = (), ignore: str | None = None
    ) -> str:
        """Run `gh api` and return its stdout, empty for a failure that holds `ignore`."""
        command = ["gh", "api", "--hostname", "github.com", "-X", method, *options, path]
        return self._run_gh(command, ignore)

    def _gh(self, arguments: Sequence[str]) -> str:
        """Run a `gh` command, which is told the host by the environment, and return its stdout."""
        return self._run_gh(["gh", *arguments], None, {"GH_HOST": "github.com"})

    def _run_gh(
        self, command: Sequence[str], ignore: str | None, environment: dict[str, str] | None = None
    ) -> str:
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=TIMEOUT_SECONDS,
                env={
                    **os.environ,
                    "GH_PROMPT_DISABLED": "1",
                    "GH_NO_UPDATE_NOTIFIER": "1",
                    **(environment or {}),
                },
            )
        except FileNotFoundError as error:
            raise GitHubError("GitHub CLI (gh) is not installed or not on PATH.") from error
        except subprocess.TimeoutExpired as error:
            raise GitHubError(f"GitHub did not answer within {TIMEOUT_SECONDS:g} s.") from error
        except (OSError, UnicodeDecodeError) as error:
            raise GitHubError(f"Could not run gh: {error}") from error
        if result.returncode == 4:
            raise GitHubError("gh is not logged in. Run `gh auth login`.")
        if result.returncode != 0:
            if ignore is not None and ignore in result.stderr:
                return ""
            raise GitHubError(_failure_message(None, result.stderr or result.stdout))
        return result.stdout

    def _open_issues(self, repo: str) -> dict[int, Issue]:
        """Every open Issue by number, one page per call."""
        issues: dict[int, Issue] = {}

        def read_page(cursor: str | None) -> dict[str, Any]:
            return self._query_repository(repo, OPEN_ISSUES_QUERY, cursor=cursor)["issues"]

        for page in _pages(read_page, "Issues"):
            for node in page["nodes"]:
                issues[node["number"]] = _parse_issue(node)
        return issues

    def _query_repository(
        self,
        repo: str,
        query: str,
        lookups: Collection[str] = (),
        cursor: str | None = None,
        deadline: _Deadline | None = None,
    ) -> dict[str, Any]:
        """Run one GraphQL query and return its `repository`, refusing any partial answer.

        The one tolerated error is GitHub saying that an alias in `lookups` names no Issue; that
        alias is then None. A `deadline` that is nearer than the limit per call cuts the call short.
        """
        owner, _, name = repo.partition("/")
        fields = {"query": query, "owner": owner, "name": name}
        if cursor is not None:
            fields["cursor"] = cursor
        command = ["gh", "api", "graphql", "--hostname", "github.com"]
        for key, value in fields.items():
            command += ["-f", f"{key}={value}"]  # -f sends the value as a raw string
        timeout = limit = TIMEOUT_SECONDS  # how long to wait, and the limit to name if in vain
        if deadline is not None and (remaining := deadline.at - time.monotonic()) < timeout:
            timeout, limit = remaining, deadline.time_limit
        too_slow = f"GitHub did not answer within {limit:g} s."
        if timeout <= 0:
            raise GitHubError(too_slow)
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout,
                env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
            )
        except FileNotFoundError as error:
            raise GitHubError("GitHub CLI (gh) is not installed or not on PATH.") from error
        except subprocess.TimeoutExpired as error:
            raise GitHubError(too_slow) from error
        except (OSError, UnicodeDecodeError) as error:
            raise GitHubError(f"Could not run gh: {error}") from error

        if result.returncode == 4:
            raise GitHubError("gh is not logged in. Run `gh auth login`.")
        try:
            answer = json.loads(result.stdout)
            errors = answer.get("errors") or []
            repository = (answer.get("data") or {}).get("repository")
        except (ValueError, AttributeError):
            errors, repository = [], None
        # gh exits 1 whenever the answer carries errors, tolerable ones included.
        if result.returncode != (1 if errors else 0) or not isinstance(repository, dict):
            raise GitHubError(_failure_message(errors, result.stderr))
        if not repository.get("hasIssuesEnabled"):  # every Issue would look gone
            raise GitHubError(f"Issues are disabled for {repo}.")
        unfound: set[str] = set()
        for error in errors:
            match error:
                case {"type": "NOT_FOUND", "path": ["repository", str(alias)]} if alias in lookups:
                    unfound.add(alias)
                case _:
                    raise GitHubError(_failure_message([error], result.stderr))
        if unfound != {alias for alias in lookups if repository[alias] is None}:
            raise GitHubError(_failure_message(errors, result.stderr))
        return repository


def _pages(read_page: Callable[[str | None], dict[str, Any]], of: str) -> Iterator[dict[str, Any]]:
    """Every page of a connection, read one after the other from the first to the last.

    `of` names what the pages hold, for the user.
    """
    cursor: str | None = None
    seen_cursors: set[str] = set()
    while True:
        page = read_page(cursor)
        yield page
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]
        if not cursor or cursor in seen_cursors:
            raise GitHubError(f"GitHub did not say where the next page of {of} starts.")
        seen_cursors.add(cursor)


def _failing_step_log(text: str) -> str:
    """The part of a GitHub Actions job log that is the step that failed: from the last group
    opened before the first error to the next group. A log with no error is returned whole.
    """
    lines = text.splitlines()
    error = next((i for i, line in enumerate(lines) if "##[error]" in line), None)
    if error is None:
        return text
    start = next((i for i in range(error, -1, -1) if "##[group]" in lines[i]), 0)
    end = next((i for i in range(error + 1, len(lines)) if "##[group]" in lines[i]), len(lines))
    return "\n".join(lines[start:end])


def _failure_message(errors: Any, stderr: str) -> str:
    first = errors[0] if isinstance(errors, list) and errors else None
    if isinstance(first, dict) and first.get("message"):
        return str(first["message"])
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    return " ".join(lines[:2]) or "gh failed without saying why."


def _parse_issue(node: dict[str, Any]) -> Issue:
    labels = node["labels"]
    names = tuple(label["name"] for label in labels["nodes"])
    if labels["totalCount"] > len(names):
        raise GitHubError(f"Issue #{node['number']} has too many labels to read.")
    author = node["author"]
    return Issue(
        node["number"],
        node["title"],
        node["body"],
        names,
        node["url"],
        author=author["login"] if author else None,
    )


def _parse_links(number: int, node: dict[str, Any]) -> IssueLinks:
    blockers = node["blockedBy"]
    numbers = tuple(int(blocker["number"]) for blocker in blockers["nodes"])
    if blockers["totalCount"] > len(numbers):
        raise GitHubError(f"Issue #{number} has too many blockers to read.")
    parent = node["parent"]
    return IssueLinks(int(parent["number"]) if parent else None, numbers)


def _parse_closed_issue(node: dict[str, Any]) -> ClosedIssue:
    reason = node["stateReason"]
    closed_at = datetime.fromisoformat(node["closedAt"]).astimezone(UTC)
    return ClosedIssue(
        **asdict(_parse_issue(node)),
        reason=reason.lower() if reason else None,
        closed_at=closed_at,
    )


def _parse_issue_of_any_state(node: dict[str, Any]) -> Issue:
    """The Issue of a node that has its state: a `ClosedIssue` if it is closed."""
    if node["state"] == "OPEN":
        return _parse_issue(node)
    if node["state"] == "CLOSED":
        return _parse_closed_issue(node)
    raise ValueError(f"unknown Issue state {node['state']!r}")


def _parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def _parse_merged(node: dict[str, Any], default_branch: str | None) -> MergedPullRequest:
    head = node["headRepository"]
    return MergedPullRequest(
        node["url"],
        _parse_time(node["createdAt"]),
        _parse_time(node["mergedAt"]),
        None if head is None else head["nameWithOwner"],
        node.get("headRefOid") or None,
        (node.get("mergeCommit") or {}).get("oid"),
        # Unless both are read it counts as another branch: waiting is cheap (ADR-0040).
        default_branch is not None and node.get("baseRefName") == default_branch,
    )


def _parse_comment(node: dict[str, Any]) -> Comment:
    author = node["author"]
    created_at = _parse_time(node["createdAt"])
    edited = node.get("lastEditedAt")
    edited_at = _parse_time(edited) if edited else None
    return Comment(author["login"] if author else None, created_at, node["body"], edited_at)
