"""The GitHub adapter: the only code that talks to GitHub. It reads, and writes only what an Issue
step does (ADR-0010): labels and a comment on an Issue, creating Issues as Sub-issues (ADR-0023),
and what the user does by hand: opening a draft Pull request (ADR-0020)."""

import json
import os
import subprocess
import time
import urllib.parse
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Protocol


class GitHubError(Exception):
    """GitHub could not give a complete answer. The message is meant for the user."""


class GitHubFeatureUnavailable(GitHubError):
    """The repo does not have a GitHub feature cdeck needs; `feature` names it."""

    def __init__(self, feature: str, message: str) -> None:
        super().__init__(message)
        self.feature = feature


@dataclass(frozen=True)
class SubIssue:
    number: int
    body: str


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    body: str
    labels: tuple[str, ...]  # names only
    url: str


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


@dataclass(frozen=True)
class Comments:
    """All of one Issue's Comments at one moment, never truncated."""

    visible: tuple[Comment, ...]  # oldest first
    hidden_count: int  # of those hidden (minimized) on GitHub, which are not in `visible`


class GitHub(Protocol):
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

    def repo_labels(self, repo: str) -> frozenset[str]:
        """The names of every label the `owner/name` repo has. Raises GitHubError unless all were
        read.
        """
        ...

    def add_labels(self, repo: str, number: int, labels: Sequence[str]) -> None:
        """Put the labels, which must exist, on the Issue; one it has already is left as it is.

        Raises GitHubError if GitHub refuses.
        """
        ...

    def remove_labels(self, repo: str, number: int, labels: Sequence[str]) -> None:
        """Take the labels off the Issue; one it doesn't have is left alone.

        Raises GitHubError if GitHub refuses.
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

    def add_sub_issue(self, repo: str, parent: int, child: int) -> None:
        """Make the Issue `child` a Sub-issue of the Issue `parent`, both of the `owner/name` repo.
        Raises GitHubError if GitHub refuses.
        """
        ...

    def sub_issues(self, repo: str, parent: int) -> list[SubIssue]:
        """The Sub-issues of the Issue `parent` of the `owner/name` repo, with their bodies, up to
        100. Raises GitHubFeatureUnavailable if the repo has no Sub-issues, else GitHubError if
        GitHub refuses.
        """
        ...

    def blocked_by(self, repo: str, number: int) -> list[int]:
        """The numbers of the Issues that block the Issue, up to 100. Raises
        GitHubFeatureUnavailable if the repo has no Issue dependencies, else GitHubError if GitHub
        refuses.
        """
        ...

    def add_blocked_by(self, repo: str, number: int, blocker: int) -> None:
        """Make the Issue `blocker` block the Issue `number`, both of the `owner/name` repo.
        Raises GitHubError if GitHub refuses.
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


TIMEOUT_SECONDS = 30  # per `gh` call, i.e. per page or batch of Issues, or page of Comments
BATCH_SIZE = 100  # tracked numbers looked up per call
NOT_UNDERSTOOD = "GitHub sent an answer cdeck does not understand."

ISSUE_FIELDS = "number title body url labels(first: 100) { totalCount nodes { name } }"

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
        "{ nodes { url createdAt mergedAt headRepository { nameWithOwner } } }"
        for alias, branch in aliases.items()
    )
    return f"""
query($owner: String!, $name: String!) {{
  repository(owner: $owner, name: $name) {{
    hasIssuesEnabled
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
        nodes {{ author {{ login }} createdAt body isMinimized }}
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
                    elif node["state"] == "OPEN":  # reopened while the pages were read
                        issues[number] = _parse_issue(node)
                    elif node["state"] == "CLOSED":
                        closed.append(_parse_closed_issue(node))
                    else:
                        raise ValueError(f"unknown Issue state {node['state']!r}")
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

    def repo_labels(self, repo: str) -> frozenset[str]:
        # --slurp is too new for older gh. With --paginate, --jq runs on each page, and `tojson`
        # turns that page's names into one line holding a JSON array, safe for any label name.
        output = self._gh_api(
            "GET",
            f"repos/{repo}/labels?per_page=100",
            ["--paginate", "--jq", "[.[].name] | tojson"],
        )
        try:
            names: set[str] = set()
            for line in output.splitlines():
                if line.strip():
                    page = json.loads(line)
                    if not isinstance(page, list) or not all(isinstance(n, str) for n in page):
                        raise TypeError(line)
                    names.update(page)
            return frozenset(names)
        except (ValueError, TypeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def add_labels(self, repo: str, number: int, labels: Sequence[str]) -> None:
        fields = [arg for label in labels for arg in ("-f", f"labels[]={label}")]
        self._rest("POST", f"repos/{repo}/issues/{number:d}/labels", fields)

    def remove_labels(self, repo: str, number: int, labels: Sequence[str]) -> None:
        for label in labels:
            name = urllib.parse.quote(label, safe="")
            self._rest("DELETE", f"repos/{repo}/issues/{number:d}/labels/{name}", ignore="404")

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

    def add_sub_issue(self, repo: str, parent: int, child: int) -> None:
        # GitHub takes the child by its id, which is not its number.
        found = self._rest("GET", f"repos/{repo}/issues/{child:d}")
        try:
            child_id = int(found["id"])
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        self._rest(
            "POST", f"repos/{repo}/issues/{parent:d}/sub_issues", ["-F", f"sub_issue_id={child_id}"]
        )

    def sub_issues(self, repo: str, parent: int) -> list[SubIssue]:
        found = self._rest(
            "GET",
            f"repos/{repo}/issues/{parent:d}/sub_issues",
            ["-F", "per_page=100"],
            ignore="404",
        )
        if found is None:
            raise GitHubFeatureUnavailable("sub-issues", "The repo does not support sub-issues.")
        try:
            return [SubIssue(int(i["number"]), str(i.get("body") or "")) for i in found]
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def blocked_by(self, repo: str, number: int) -> list[int]:
        found = self._rest(
            "GET",
            f"repos/{repo}/issues/{number:d}/dependencies/blocked_by",
            ["-F", "per_page=100"],
            ignore="404",
        )
        if found is None:
            raise GitHubFeatureUnavailable(
                "issue dependencies", "The repo does not support issue dependencies."
            )
        try:
            return [int(i["number"]) for i in found]
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error

    def add_blocked_by(self, repo: str, number: int, blocker: int) -> None:
        # GitHub takes the blocker by its id, which is not its number.
        found = self._rest("GET", f"repos/{repo}/issues/{blocker:d}")
        try:
            blocker_id = int(found["id"])
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        self._rest(
            "POST",
            f"repos/{repo}/issues/{number:d}/dependencies/blocked_by",
            ["-F", f"issue_id={blocker_id}"],
        )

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
                    merged = tuple(_parse_merged(node) for node in repository[alias]["nodes"])
                    if merged:
                        found[branch] = merged
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise GitHubError(NOT_UNDERSTOOD) from error
        return found

    def create_draft_pull_request(self, repo: str, branch: str, title: str, body: str) -> str:
        default = self._gh(
            ["repo", "view", repo, "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name"]
        ).strip()
        if not default:
            raise GitHubError(f"GitHub did not say which branch is the default of {repo}.")
        output = self._gh(
            ["pr", "create", "--repo", repo, "--head", branch, "--base", default, "--draft"]
            + ["--title", title, "--body", body]
        )
        # gh prints the new Pull request's URL last.
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if not lines or not lines[-1].startswith("https://"):
            raise GitHubError(NOT_UNDERSTOOD)
        return lines[-1]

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
    return Issue(node["number"], node["title"], node["body"], names, node["url"])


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


def _parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def _parse_merged(node: dict[str, Any]) -> MergedPullRequest:
    head = node["headRepository"]
    return MergedPullRequest(
        node["url"],
        _parse_time(node["createdAt"]),
        _parse_time(node["mergedAt"]),
        None if head is None else head["nameWithOwner"],
    )


def _parse_comment(node: dict[str, Any]) -> Comment:
    author = node["author"]
    created_at = datetime.fromisoformat(node["createdAt"]).astimezone(UTC)
    return Comment(author["login"] if author else None, created_at, node["body"])
