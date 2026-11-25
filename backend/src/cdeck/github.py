"""The GitHub adapter: the only code that talks to GitHub. It only reads."""

import json
import os
import subprocess
from dataclasses import dataclass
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
class Snapshot:
    """A repo's Issues at one moment: every open one, never pull requests, never truncated."""

    open_issues: tuple[Issue, ...]


class GitHub(Protocol):
    def snapshot(self, repo: str) -> Snapshot:
        """Read the `owner/name` repo. Raises GitHubError unless the snapshot is complete."""
        ...


TIMEOUT_SECONDS = 30  # per `gh` call, i.e. per page of Issues

OPEN_ISSUES_QUERY = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    hasIssuesEnabled
    issues(states: OPEN, first: 100, after: $cursor,
           orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes { number title body url labels(first: 100) { totalCount nodes { name } } }
    }
  }
}
"""


class GhCli:
    """Reads GitHub through the `gh` CLI and its existing login; cdeck holds no credentials."""

    def snapshot(self, repo: str) -> Snapshot:
        owner, _, name = repo.partition("/")
        issues: dict[int, Issue] = {}
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            fields = {"query": OPEN_ISSUES_QUERY, "owner": owner, "name": name}
            if cursor is not None:
                fields["cursor"] = cursor
            repository = self._query_repository(fields)
            try:
                if not repository["hasIssuesEnabled"]:
                    raise GitHubError(f"Issues are disabled for {repo}.")
                page = repository["issues"]
                for node in page["nodes"]:
                    issues[node["number"]] = _parse_issue(node)
                if not page["pageInfo"]["hasNextPage"]:
                    return Snapshot(open_issues=tuple(issues.values()))
                cursor = page["pageInfo"]["endCursor"]
                if not cursor or cursor in seen_cursors:
                    raise GitHubError("GitHub did not say where the next page of Issues starts.")
                seen_cursors.add(cursor)
            except (KeyError, TypeError) as error:
                raise GitHubError("GitHub sent an answer cdeck does not understand.") from error

    def _query_repository(self, fields: dict[str, str]) -> dict[str, Any]:
        """Run one GraphQL query and return its `repository`, refusing any partial answer."""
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
            errors = answer.get("errors")
            repository = (answer.get("data") or {}).get("repository")
        except (ValueError, AttributeError):
            answer, errors, repository = None, None, None
        if result.returncode != 0 or errors or not isinstance(repository, dict):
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
