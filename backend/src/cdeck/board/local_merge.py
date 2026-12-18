"""A merge cdeck made itself with git (ADR-0050), as the record a finish needs: what a merged
Pull request is to `merged_pull_requests`, for a Project with no GitHub repo.
"""

from dataclasses import dataclass
from datetime import datetime

from cdeck.github import MergedPullRequest


@dataclass(frozen=True)
class LocalMerge:
    """A branch merged by `git` into the default branch, as far as finishing its Task needs."""

    merged_at: datetime  # UTC
    head_commit: str  # the branch's tip that was merged
    merge_commit: str  # the merge commit made in the target branch
    target_branch: str
    pushed: bool  # to `origin`; else made in the main checkout
    url: None = None  # there is no Pull request
    into_default: bool = True


# What a finish is handed: a merged Pull request GitHub reported, or a merge cdeck made.
Merge = MergedPullRequest | LocalMerge
