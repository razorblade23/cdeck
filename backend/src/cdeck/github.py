"""The GitHub adapter: the only code that talks to GitHub. It only reads."""

import json
import os
import subprocess
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol


class GitHubError(Exception):
    """GitHub could not give a complete answer. The message is meant for the user."""


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    body: str
    labels: tuple[str, ...]  # names only
    url: str


@dataclass(frozen=True)
class ClosedIssue:
    number: int
    reason: str | None  # "completed", "not_planned", "duplicate", another GitHub value or none
    closed_at: datetime  # UTC


@dataclass(frozen=True)
class Snapshot:
    """A repo's Issues at one moment: every open one, never pull requests, never truncated.

    Each tracked number that isn't among the open Issues is in `closed` or in `gone`.
    """

    open_issues: tuple[Issue, ...]
    closed: tuple[ClosedIssue, ...] = ()
    gone: frozenset[int] = frozenset()  # deleted, transferred, or not an Issue


class GitHub(Protocol):
    def snapshot(self, repo: str, tracked: Collection[int]) -> Snapshot:
        """Read the `owner/name` repo, accounting for every `tracked` Issue number.

        Raises GitHubError unless the snapshot is complete. A repo that can't be found is such a
        failure, never a set of gone Issues.
        """
        ...


TIMEOUT_SECONDS = 30  # per `gh` call, i.e. per page or batch of Issues
BATCH_SIZE = 100  # tracked numbers looked up per call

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
            raise GitHubError("GitHub sent an answer cdeck does not understand.") from error
        return Snapshot(tuple(issues.values()), tuple(closed), frozenset(gone))

    def _open_issues(self, repo: str) -> dict[int, Issue]:
        """Every open Issue by number, one page per call."""
        issues: dict[int, Issue] = {}
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            page = self._query_repository(repo, OPEN_ISSUES_QUERY, cursor=cursor)["issues"]
            for node in page["nodes"]:
                issues[node["number"]] = _parse_issue(node)
            if not page["pageInfo"]["hasNextPage"]:
                return issues
            cursor = page["pageInfo"]["endCursor"]
            if not cursor or cursor in seen_cursors:
                raise GitHubError("GitHub did not say where the next page of Issues starts.")
            seen_cursors.add(cursor)

    def _query_repository(
        self, repo: str, query: str, lookups: Collection[str] = (), cursor: str | None = None
    ) -> dict[str, Any]:
        """Run one GraphQL query and return its `repository`, refusing any partial answer.

        The one tolerated error is GitHub saying that an alias in `lookups` names no Issue; that
        alias is then None.
        """
        owner, _, name = repo.partition("/")
        fields = {"query": query, "owner": owner, "name": name}
        if cursor is not None:
            fields["cursor"] = cursor
        command = ["gh", "api", "graphql", "--hostname", "github.com"]
        for key, value in fields.items():
            command += ["-f", f"{key}={value}"]  # -f sends the value as a raw string
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=TIMEOUT_SECONDS,
                env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
            )
        except FileNotFoundError as error:
            raise GitHubError("GitHub CLI (gh) is not installed or not on PATH.") from error
        except subprocess.TimeoutExpired as error:
            raise GitHubError(f"GitHub did not answer within {TIMEOUT_SECONDS} s.") from error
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


def _parse_closed_issue(node: dict[str, Any]) -> ClosedIssue:
    reason = node["stateReason"]
    closed_at = datetime.fromisoformat(node["closedAt"]).astimezone(UTC)
    return ClosedIssue(node["number"], reason.lower() if reason else None, closed_at)
