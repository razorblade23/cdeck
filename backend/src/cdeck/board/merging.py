"""The rules of Merge (ADR-0042, ADR-0050): assessing a Task's branch for merging, merging it, and
finishing the Task once GitHub has merged it. The press of a button in cdeck is the first caller, a
Merge step the second, and they differ only in which findings stop them. A Project with no GitHub
repo merges with git instead (`merge_locally`), by a press only: a merge commit on the default
branch, pushed to `origin` where there is one.

`assess` gives every finding as data and decides nothing: `press_refusal` is the one small place
that says which findings refuse a press. `merge` pushes the branch, makes the Pull request ready
and merges it, and records nothing on the board; `finish_after_merge` finishes the Task the way a
Sync would, so that a Sync afterwards finds nothing left to do. The rules for when a Pull request
may be had at all (an unfinished Run, no new commits, ...) are those of `pull_requests`.

cdeck never deletes a branch and never uses administrator rights to pass a rule on GitHub.
"""

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from sqlmodel import Session, col, select

from cdeck.board import merged_pull_requests, pull_requests, sync, task_numbers
from cdeck.board.errors import InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.local_merge import LocalMerge, Merge
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, MergeRefused, deleted_by_hand
from cdeck.github import (
    MERGE_METHODS,
    Checks,
    GitHub,
    GitHubError,
    MergedPullRequest,
    OpenPullRequest,
)
from cdeck.session_host import SessionHost, SessionHostError
from cdeck.workflows import readiness
from cdeck.workflows.models import UNFINISHED_RUN_STATES, Run

logger = logging.getLogger(__name__)

# The findings that refuse a press. Every other finding is a warning shown in the dialog.
PRESS_REFUSES = frozenset({"unavailable", "conflict", "wrong_base"})
GITHUB_FOLDER = ".github/"


@dataclass(frozen=True)
class Finding:
    """One thing found of a branch about to be merged, with words for the user."""

    code: str  # stable: unavailable, conflict, conflict_unchecked, wrong_base, github_changes,
    # github_changes_unchecked, uncommitted_work, checks_running, checks_failed,
    # main_checkout_session, parent_run_unfinished
    message: str
    detail: str = ""  # what a Merge step adds to its own words: files, checks or an error
    files: tuple[str, ...] = ()  # of a `conflict`, every file in Conflict


@dataclass(frozen=True)
class Assessment:
    """What asking GitHub and git found of a Task's branch, with no decision made on it."""

    available: bool  # False for a Project with no GitHub repo that has no branch to merge
    title: str  # what the dialog starts with
    body: str
    findings: tuple[Finding, ...] = ()
    head: str | None = None  # the commit of the branch that was assessed
    pull_request: OpenPullRequest | None = None  # the open one GitHub shows for the branch
    merged: MergedPullRequest | None = None  # GitHub merged the assessed head already
    checks: Checks | None = None  # of the open Pull request's head; None where there is none
    checks_unread: bool = False  # GitHub could not be asked
    methods: tuple[str, ...] = MERGE_METHODS  # those the repository allows, as far as known
    default_method: str = "merge"  # the Project's, or the first the repository allows
    repo: str | None = None
    branch: str | None = None
    worktree: str | None = None
    local: bool = False  # no GitHub repo: a press merges with git (ADR-0050)
    target: str | None = None  # the branch a local merge goes into
    pushes: bool = False  # a local merge is pushed to `origin`
    remote_host: str | None = None  # the host of `origin`, where a local merge pushes to it

    def has(self, code: str) -> bool:
        return any(finding.code == code for finding in self.findings)


@dataclass(frozen=True)
class Merged:
    """What was merged. The Task is not finished by it (`finish_after_merge` does that)."""

    url: str
    head: str
    method: str
    merge_commit: str | None  # None where GitHub could not be read back
    pull: MergedPullRequest | None  # as GitHub holds it; None where it could not be read back


@dataclass(frozen=True)
class Finished:
    finished: bool  # the Task is in Done
    note: str | None  # in words, when it is not


@dataclass(frozen=True)
class MergeOutcome:
    url: str | None  # of the Pull request; None for a Local merge
    head: str
    method: str
    merge_commit: str | None
    finished: bool
    note: str | None
    target_branch: str | None = None  # the branch a Local merge went into
    pushed: bool = False  # to `origin`


def press_refusal(assessment: Assessment) -> Finding | None:
    """The finding that refuses a press of Merge, if one does. A Merge step decides for itself."""
    return next((f for f in assessment.findings if f.code in PRESS_REFUSES), None)


def assess(
    db: Session,
    git: Git,
    github: GitHub,
    task_id: int,
    *,
    own_run: int | None = None,
    read_checks: bool = True,
    pull_request_only: bool = False,
    host: SessionHost | None = None,
) -> Assessment:
    """Ask GitHub and git about the Task's branch. Writes nothing. Raises UpstreamFailure where
    GitHub can't say what Pull request the branch has; what else it can't say is a finding or
    leaves a default.

    A Merge step asks with `own_run`, its Run's id: that Run is the one asking, so it does not
    count as an unfinished Run in the way. Any other does, and a press never gives it. It reads the
    checks itself (`read_checks=False` where the caller reads them, or must not), and only by
    Pull request (`pull_request_only`): a Project with no GitHub repo is then unavailable, and no
    Local merge is looked at.

    With `host`, a Local merge into the main checkout warns of a live Session running there.
    """
    standing = pull_requests.read_standing(db, task_id, own_run)
    task = get_task(db, task_id)
    created_at, left_done_at = task.created_at, task.left_done_at
    repo, branch, worktree = standing.repo, standing.branch, standing.worktree
    title, body = standing.title, standing.body
    local = repo is None and not pull_request_only and branch is not None and worktree is not None
    in_main = _main_checkout_session(db, host, task.project_id) if local else None
    parent_unfinished = _parent_run_findings(db, task_id)
    db.commit()
    if repo is None:
        if not local:
            return Assessment(False, title, body)
        return _assess_local(git, standing, parent_unfinished, in_main)
    base = Assessment(True, title, body, repo=repo, branch=branch, worktree=worktree)
    if (reason := pull_requests.board_reason(standing)) is not None:
        return _with(base, [Finding("unavailable", reason)])
    assert branch is not None and worktree is not None
    if deleted_by_hand(worktree):
        return _with(base, [Finding("unavailable", pull_requests.WORKTREE_GONE)])
    try:
        head = git.branch_head(worktree, branch)
    except GitError as error:
        return _with(base, [Finding("unavailable", f"Could not read the branch {branch}: {error}")])
    base = _with(base, [], head=head)
    # Every remote read is asked at once, and each answer is taken where it was taken when they
    # were asked one after another, so that what is found, and what fails, stays the same. The git
    # commands run in one worker, in order: two in the same repository at once can fight over its
    # locks. No worker touches the database, and none outlives the assessment.
    pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="cdeck-assess")
    try:
        pull_asked = pool.submit(github.pull_request, repo, branch)
        merged_asked = pool.submit(github.merged_pull_requests, repo, {branch})
        methods_asked = pool.submit(_methods, github, repo)
        default_asked = pool.submit(github.default_branch, repo)
        git_asked = pool.submit(_git_findings, git, standing, worktree, branch)
        try:
            pull = pull_asked.result()
            checks_asked = (
                pool.submit(github.checks, repo, pull.head_commit)
                if pull is not None and read_checks
                else None
            )
            merged_before = merged_asked.result().get(branch, ())
        except GitHubError as error:
            raise UpstreamFailure(
                "github_unavailable", f"Could not ask GitHub about the branch {branch}: {error}"
            ) from error
        own = merged_pull_requests.own_merges(created_at, left_done_at, repo, merged_before)
        merged = max(
            (p for p in own if p.into_default and p.head_commit == head),
            key=lambda p: p.merged_at,
            default=None,
        )
        methods = methods_asked.result()
        chosen = standing.merge_method if standing.merge_method in methods else methods[0]
        base = _with(
            base, [], pull_request=pull, merged=merged, methods=methods, default_method=chosen
        )
        if merged is not None:  # nothing else matters: merging it again is no more than finishing
            return base
        reason, git_findings = git_asked.result()
        if reason is not None:
            return _with(base, [Finding("unavailable", reason)])
        findings: list[Finding] = []
        checks, unread = None, False
        if pull is not None:
            findings += _base_findings(default_asked, repo, pull)
            if checks_asked is not None:
                checks, unread = _read_checks(checks_asked, pull)
                findings += _check_findings(checks)
        findings += git_findings
        findings += parent_unfinished
        return _with(base, findings, checks=checks, checks_unread=unread)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def _main_checkout_session(db: Session, host: SessionHost | None, project_id: int) -> str | None:
    """The Project's main checkout, if a live Session runs in it: that of a Task of the Project
    with no Worktree. None where there is none, or the Sessions can't be asked.
    """
    if host is None:
        return None
    try:
        live = {session.task_id for session in host.live_sessions()}
    except SessionHostError as error:
        logger.warning("Could not ask which Sessions are live: %s", error)
        return None
    if not live:
        return None
    query = select(Task.id).where(
        Task.project_id == project_id, col(Task.id).in_(live), col(Task.worktree_path).is_(None)
    )
    if db.exec(query).first() is None:
        return None
    return get_project(db, project_id).working_dir


def _parent_run_findings(db: Session, task_id: int) -> list[Finding]:
    """The warning that a Parent Run which began a Child Run of the Task is unfinished."""
    begun_by = select(Run.parent_run_id).where(
        Run.task_id == task_id, col(Run.parent_run_id).is_not(None)
    )
    query = (
        select(Task)
        .join(Run, col(Run.task_id) == Task.id)
        .where(col(Run.id).in_(begun_by), col(Run.state).in_(UNFINISHED_RUN_STATES))
    )
    if (parent := db.exec(query).first()) is None:
        return []
    message = (
        f"The Parent Run on T-{parent.number} {parent.title} is not finished yet: merging now "
        "brings this Child Task's work into the default branch before the Parent Task's."
    )
    return [Finding("parent_run_unfinished", message)]


def _assess_local(
    git: Git,
    standing: pull_requests.Standing,
    parent_unfinished: list[Finding],
    in_main: str | None = None,
) -> Assessment:
    """The assessment of a Project with no GitHub repo (ADR-0050): the same findings that git and
    the board give, with where the Local merge would go; nothing is asked of GitHub. `in_main` is
    the main checkout where a live Session runs in it.
    """
    branch, worktree = standing.branch, standing.worktree
    assert branch is not None and worktree is not None
    base = Assessment(
        True, standing.title, standing.body, branch=branch, worktree=worktree, local=True
    )
    if (reason := pull_requests.board_reason(standing)) is not None:
        return _with(base, [Finding("unavailable", reason)])
    if deleted_by_hand(worktree):
        return _with(base, [Finding("unavailable", pull_requests.WORKTREE_GONE)])
    try:
        head = git.branch_head(worktree, branch)
    except GitError as error:
        return _with(base, [Finding("unavailable", f"Could not read the branch {branch}: {error}")])
    reason, warning, target = pull_requests.local_merge_reason(git, standing)
    if reason is not None or target is None:
        return _with(base, [Finding("unavailable", str(reason))], head=head)
    base = _with(
        base,
        [],
        head=head,
        target=target.branch,
        pushes=target.pushes,
        remote_host=target.remote_host,
    )
    findings = _conflict_findings(git, worktree, branch)
    if warning is not None:
        findings.append(Finding("uncommitted_work", warning))
    if in_main is not None and not target.pushes:  # it fast-forwards the main checkout
        findings.append(
            Finding(
                "main_checkout_session",
                f"A Session is running in {in_main}: the merge will change its files under it.",
            )
        )
    return _with(base, findings + parent_unfinished)


def _git_findings(
    git: Git, standing: pull_requests.Standing, worktree: str, branch: str
) -> tuple[str | None, list[Finding]]:
    """What git says of the branch, asked in order: the reason it can't be merged, if it can't,
    or else the findings of git, in the order they are shown.
    """
    reason, warning = pull_requests.reason_and_warning(git, standing)
    if reason is not None:
        return reason, []
    findings = _conflict_findings(git, worktree, branch)
    findings += _github_folder_findings(git, worktree, branch)
    if warning is not None:
        findings.append(Finding("uncommitted_work", warning))
    return None, findings


def _with(found: Assessment, findings: list[Finding], **changes) -> Assessment:
    return replace(found, findings=(*found.findings, *findings), **changes)


def _methods(github: GitHub, repo: str) -> tuple[str, ...]:
    """The methods the repository allows; all three if GitHub can't say, and then GitHub decides
    at the merge.
    """
    return _ask_methods(github, repo)[0]


def _ask_methods(github: GitHub, repo: str) -> tuple[tuple[str, ...], bool]:
    """The methods, and whether GitHub was asked successfully."""
    try:
        allowed = github.allowed_merge_methods(repo)
    except GitHubError as error:
        logger.warning("Could not read the merge methods of %s: %s", repo, error)
        return MERGE_METHODS, False
    return allowed or MERGE_METHODS, bool(allowed)


@dataclass(frozen=True)
class MethodsRead:
    available: bool  # the Project has a GitHub repo
    methods: tuple[str, ...]
    asked: bool


def read_methods(db: Session, github: GitHub, project_id: int) -> MethodsRead:
    """The merge methods the Project's repository allows, for Edit project. Never fails on GitHub:
    where it can't be asked all three are given and `asked` is False.
    """
    repo = get_project(db, project_id).github_repo
    db.commit()  # no transaction stays open while GitHub is asked
    if repo is None:
        return MethodsRead(False, MERGE_METHODS, False)
    methods, asked = _ask_methods(github, repo)
    return MethodsRead(True, methods, asked)


def _base_findings(default_asked: Future[str], repo: str, pull: OpenPullRequest) -> list[Finding]:
    try:
        default = default_asked.result()
    except GitHubError as error:
        raise UpstreamFailure(
            "github_unavailable", f"Could not ask GitHub for the default branch of {repo}: {error}"
        ) from error
    if pull.base == default:
        return []
    return [
        Finding(
            "wrong_base",
            f"The open Pull request merges into {pull.base}, not into the default branch "
            f"{default}. cdeck merges only into the default branch: merge it on GitHub.",
        )
    ]


def _read_checks(checks_asked: Future[Checks], pull: OpenPullRequest) -> tuple[Checks | None, bool]:
    try:
        return checks_asked.result(), False
    except GitHubError as error:
        logger.warning("Could not read the checks of %s: %s", pull.url, error)
        return None, True


def _check_findings(checks: Checks | None) -> list[Finding]:
    if checks is None:
        return []
    if checks.state == "running":
        return [Finding("checks_running", "Checks are still running on the Pull request.")]
    if checks.state == "failed":
        names = ", ".join(check.name for check in checks.failed)
        return [Finding("checks_failed", f"A check failed on the Pull request: {names}.", names)]
    return []


def _conflict_findings(git: Git, worktree: str, branch: str) -> list[Finding]:
    try:
        files = git.default_branch_conflicts(worktree, branch)
    except GitError as error:
        return [
            Finding(
                "conflict_unchecked",
                f"Could not tell whether the branch conflicts with the default branch: {error}",
                str(error),
            )
        ]
    if not files:
        return []
    listed = ", ".join(files[:5]) + (f" and {len(files) - 5} more" if len(files) > 5 else "")
    return [
        Finding(
            "conflict",
            _conflict_words(listed, "Resolve it in a Session, then merge."),
            listed,
            files=tuple(files),
        )
    ]


def _conflict_words(listed: str, then: str) -> str:
    return f"The branch conflicts with the default branch in {listed}. {then}"


def offering_an_agent(assessment: Assessment) -> Assessment:
    """The assessment with the Conflict's words saying that an Agent may resolve it too, where the
    dialog offers that (ADR-0068).
    """
    then = "Let an Agent resolve it, or resolve it in a Session, then merge."
    return replace(
        assessment,
        findings=tuple(
            replace(f, message=_conflict_words(f.detail, then)) if f.code == "conflict" else f
            for f in assessment.findings
        ),
    )


def _github_folder_findings(git: Git, worktree: str, branch: str) -> list[Finding]:
    try:
        changed = [d.path for d in git.diff_stat(worktree, branch)]
    except GitError as error:
        return [
            Finding(
                "github_changes_unchecked",
                f"Could not tell whether the branch changes anything under {GITHUB_FOLDER}: "
                f"{error}",
                str(error),
            )
        ]
    # The folder itself is listed by its bare name where the branch makes it a file or a link.
    under = [p for p in changed if p.startswith(GITHUB_FOLDER) or p == GITHUB_FOLDER.rstrip("/")]
    if not under:
        return []
    return [
        Finding(
            "github_changes",
            f"The branch changes {len(under)} file{'s' if len(under) != 1 else ''} under "
            f"{GITHUB_FOLDER}, which can run on GitHub once merged: look at "
            f"{'them' if len(under) != 1 else 'it'} first.",
            ", ".join(under[:5]) + (f" and {len(under) - 5} more" if len(under) > 5 else ""),
        )
    ]


@dataclass(frozen=True)
class Prepared:
    """A branch pushed and its Pull request open and ready for review, or already merged."""

    url: str
    head: str
    method: str
    merged: Merged | None  # set where the assessed head was merged already: nothing is left to do


def merge(
    git: Git,
    github: GitHub,
    task_id: int,
    assessment: Assessment,
    method: str,
    title: str = "",
    body: str = "",
) -> Merged:
    """Prepare the assessed branch and complete its merge, one after the other, as a press does.
    The caller has decided that the findings allow it. The Task is not finished here.
    """
    prepared = prepare(git, github, task_id, assessment, method, title, body)
    return complete(github, task_id, assessment, prepared)


def prepare(
    git: Git,
    github: GitHub,
    task_id: int,
    assessment: Assessment,
    method: str,
    title: str = "",
    body: str = "",
) -> Prepared:
    """Push the assessed branch without forcing, and open its Pull request ready for review or
    mark the draft ready. If the assessed head was merged already, nothing is done.

    A Merge step reads the checks of the pushed commit between this and `complete`. A refusal is
    raised with its reason, and leaves the Task as it was.
    """
    assert assessment.repo and assessment.branch and assessment.worktree and assessment.head
    repo, branch, head = assessment.repo, assessment.branch, assessment.head
    if assessment.merged is not None:
        done = _merged_as(assessment.merged, head, method)
        return Prepared(done.url, head, method, done)
    if method not in MERGE_METHODS:
        raise InvalidInput("merge_method_unknown", f"{method!r} is not a merge method.")
    pull = assessment.pull_request
    if pull is None and not title.strip():
        raise InvalidInput("pull_request_title_missing", "A Pull request needs a title.")
    try:
        git.push_branch(assessment.worktree, branch)
    except GitError as error:
        raise RuleViolation(
            "push_failed",
            f"Could not push the branch {branch}, so nothing was merged: {error}",
            task_id=task_id,
        ) from error
    try:
        if pull is None:
            url = github.create_ready_pull_request(repo, branch, title.strip(), body)
        else:
            url = pull.url
            if pull.draft:
                github.mark_ready(repo, url)
    except GitHubError as error:
        raise UpstreamFailure(
            "github_unavailable",
            f"The branch {branch} was pushed, but its Pull request could not be made ready: "
            f"{error}",
        ) from error
    return Prepared(url, head, method, None)


def complete(github: GitHub, task_id: int, assessment: Assessment, prepared: Prepared) -> Merged:
    """Merge the prepared Pull request by its method, telling GitHub the head commit assessed so
    that nothing else is merged. If GitHub's answer is lost, it is asked whether the merge was
    made. A refusal by GitHub is raised with its reason. The Task is not finished here.

    `gh pr merge` can succeed without merging (a merge queue, auto-merge): if GitHub answers the
    read-back with no merge and says the Pull request is still open, that is refused in words,
    and nothing is recorded: once GitHub merges it a Sync finishes the Task. Only a GitHub that
    could not be asked leaves the merge taken as made, to be read back by the next Sync.
    """
    if prepared.merged is not None:
        return prepared.merged
    assert assessment.repo and assessment.branch
    repo, branch, head, url = assessment.repo, assessment.branch, prepared.head, prepared.url
    try:
        github.merge_open_pull_request(repo, url, prepared.method, head)
    except GitHubError as error:
        # The merge may have been made though the answer was lost.
        already = read_back(github, repo, branch, url)
        if already is not None and already.head_commit == head:
            return _merged_as(already, head, prepared.method)
        raise RuleViolation(
            "merge_refused", f"GitHub did not merge the Pull request: {error}", task_id=task_id
        ) from error
    try:
        found = _read(github, repo, branch, url)
        still_open = found is None and github.open_pull_request(repo, branch) == url
    except GitHubError as error:
        logger.warning("Could not read back the merged Pull request %s: %s", url, error)
        found, still_open = None, False
    if still_open:
        raise RuleViolation(
            "merge_refused",
            "GitHub took the request but has not merged the Pull request, as with a merge "
            "queue or auto-merge. Nothing was recorded; once GitHub merges it, a Sync "
            "finishes the Task.",
            task_id=task_id,
        )
    return _merged_as(found, head, prepared.method, url)


def read_commit_checks(github: GitHub, repo: str, commit: str) -> Checks | None:
    """The checks of exactly this commit, as GitHub has them; None where it could not be asked."""
    try:
        return github.checks(repo, commit)
    except GitHubError as error:
        logger.warning("Could not read the checks of %s in %s: %s", commit, repo, error)
        return None


def _merged_as(
    pull: MergedPullRequest | None, head: str, method: str, url: str | None = None
) -> Merged:
    return Merged(
        pull.url if pull else str(url), head, method, pull.merge_commit if pull else None, pull
    )


def _read(github: GitHub, repo: str, branch: str, url: str) -> MergedPullRequest | None:
    """The merged Pull request at the URL as GitHub holds it, None if GitHub answered that it
    has none. Raises GitHubError if it could not be asked.
    """
    found = github.merged_pull_requests(repo, {branch}).get(branch, ())
    return max((p for p in found if p.url == url), key=lambda p: p.merged_at, default=None)


def read_back(github: GitHub, repo: str, branch: str, url: str) -> MergedPullRequest | None:
    """The merged Pull request at the URL as GitHub holds it, None if it has none or can't be
    read.
    """
    try:
        return _read(github, repo, branch, url)
    except GitHubError as error:
        logger.warning("Could not read back the merged Pull request %s: %s", url, error)
        return None


def finish_after_merge(
    db: Session,
    git: Git,
    host: SessionHost,
    changed: Callable[[], object],
    task_id: int,
    merged: Merged,
) -> Finished:
    """Finish the Task, and the Child Tasks its merge combined, as a Sync would on reading the
    merged Pull request, in the Project's turn, and then do what a Sync does once its turn is
    over. The caller then has the Queue looked at. A Sync afterwards finds nothing left to do.

    If the merged Pull request could not be read back, nothing is finished: the next Sync does
    it. A Parent Task with Child Tasks still open is not finished either, as in a Sync.
    """
    if merged.pull is None:
        return Finished(
            False,
            "The merge went through, but the merged Pull request could not be "
            "read back from GitHub. The next Sync will finish the Task.",
        )
    return _finish(db, git, host, changed, task_id, merged.pull)


def finish_after_local_merge(
    db: Session,
    git: Git,
    host: SessionHost,
    changed: Callable[[], object],
    task_id: int,
    merged: LocalMerge,
) -> Finished:
    """Finish the Task, and the Child Tasks its merge combined, as `finish_after_merge` does for
    a merged Pull request, from a Local merge (ADR-0050). The merge is recorded on
    the Task as its own act, so that the Runs waiting for it are freed (ADR-0040) even where git
    can't be read for it.
    """
    return _finish(db, git, host, changed, task_id, merged)


def _finish(
    db: Session,
    git: Git,
    host: SessionHost,
    changed: Callable[[], object],
    task_id: int,
    merged: Merge,
) -> Finished:
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    project_id, repo, branch, directory = (
        project.id,
        project.github_repo or "",  # none for a Local merge
        task.worktree_branch,
        project.working_dir,
    )
    db.commit()
    if branch is None or (not repo and not isinstance(merged, LocalMerge)):
        return Finished(False, "The merge went through, but finishing the Task failed.")
    read = merged_pull_requests.MergeRead({task_id: branch}, {branch: (merged,)})
    finished: list[int] = []
    try:
        with sync.hold_sync_turn(project_id, repo):
            try:
                lock_out_other_changes(db)
                finished = merged_pull_requests.finish_merged(
                    db, git, directory, project_id, repo, read
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
    except Exception:
        logger.exception(
            "Finishing %s after its merge failed", task_numbers.log_name(db.get_bind(), task_id)
        )
        return Finished(
            False,
            "The merge went through, but finishing the Task failed. The next Sync will finish it.",
        )
    sync.settle_after_turn(db, host, git, changed, project_id, repo, finished, read)
    column = get_task(db, task_id).column
    db.commit()
    if column == "done":
        return Finished(True, None)
    return Finished(
        False,
        "The merge went through, but this Task has Child Tasks that are not done, so it stays "
        "where it is: finish or move them, then move this Task to Done.",
    )


def branch_moved(task_id: int) -> RuleViolation:
    return RuleViolation(
        "branch_moved",
        "The branch has changed since this was shown: nothing was merged. Look again.",
        task_id=task_id,
    )


def merge_by_hand(
    db: Session,
    git: Git,
    github: GitHub,
    host: SessionHost,
    changed: Callable[[], object],
    task_id: int,
    *,
    title: str,
    body: str,
    method: str | None,
    expected_head: str,
    on_assessed: Callable[[Assessment], object] = lambda _: None,
    await_checks: Callable[[Assessment, Prepared], tuple[Assessment, Prepared]] | None = None,
) -> MergeOutcome:
    """The press of Merge: assess the branch, refuse if a finding of `press_refusal` or a moved
    branch says so, merge, and finish the Task. The caller has the Queue looked at. A Project with
    no GitHub repo merges with git (`merge_locally`), and has no method to choose.

    With `await_checks`, the checks of the pushed commit are waited for between the push and the
    merge (ADR-0086): it is given the assessment and what was prepared, and returns both as they are
    to be merged. A Local merge and a head GitHub merged already have nothing to wait for.
    """
    assessment = assess(db, git, github, task_id, read_checks=False, host=host)
    on_assessed(assessment)
    if not assessment.available:
        raise RuleViolation(
            "project_without_repo", "This Task's Project has no GitHub repo.", task_id=task_id
        )
    if (refusal := press_refusal(assessment)) is not None:
        raise RuleViolation(refusal.code, refusal.message, task_id=task_id)
    if assessment.head != expected_head:
        raise branch_moved(task_id)
    merged_before = assessment.merged is not None
    if assessment.local:
        done = merge_locally(db, git, host, changed, task_id, assessment)
    else:
        method = method or assessment.default_method
        prepared = prepare(git, github, task_id, assessment, method, title, body)
        if await_checks is not None and prepared.merged is None:
            assessment, prepared = await_checks(assessment, prepared)
            merged_before = prepared.merged is not None
        merged = complete(github, task_id, assessment, prepared)
        outcome = finish_after_merge(db, git, host, changed, task_id, merged)
        done = MergeOutcome(
            merged.url,
            merged.head,
            merged.method,
            merged.merge_commit,
            outcome.finished,
            outcome.note,
        )
    if not merged_before:  # else GitHub had merged it: this press only finishes the Task
        _note_merged_anyway(db, task_id, done.head)
    return done


def _note_merged_anyway(db: Session, task_id: int, head: str) -> None:
    try:
        readiness.note_merged_anyway(db, task_id, head)
    except Exception:  # the merge went through, and its answer must reach the user
        db.rollback()
        logger.exception(
            "Could not note on %s what was merged past",
            task_numbers.log_name(db.get_bind(), task_id),
        )


# What a refusal of a local merge is called, by the kind git gave it.
_LOCAL_REFUSALS = {
    "no_target": "unavailable",
    "conflict": "conflict",
    "uncommitted_changes": "uncommitted_changes",
    "push_failed": "push_failed",
}


def merge_locally(
    db: Session,
    git: Git,
    host: SessionHost,
    changed: Callable[[], object],
    task_id: int,
    assessment: Assessment,
) -> MergeOutcome:
    """Merge the assessed branch into its target with git, as a merge commit (ADR-0050), and finish
    the Task. A refusal is raised with git's words and leaves the Task, its branch, the main
    checkout and `origin` as they were.
    """
    assert assessment.branch and assessment.worktree and assessment.head and assessment.target
    branch, head = assessment.branch, assessment.head
    name = task_numbers.name_of(db, task_id)
    db.rollback()  # no transaction stays open while git merges
    message = f"Merge branch '{branch}' ({name} {assessment.title})"
    try:
        commit = git.merge_branch(assessment.worktree, branch, head, message)
    except MergeRefused as error:
        raise RuleViolation(_LOCAL_REFUSALS[error.kind], str(error), task_id=task_id) from error
    except GitError as error:
        raise RuleViolation(
            "merge_failed", f"Could not merge, so nothing was merged: {error}", task_id=task_id
        ) from error
    merged = LocalMerge(datetime.now(UTC), head, commit, assessment.target, assessment.pushes)
    outcome = finish_after_local_merge(db, git, host, changed, task_id, merged)
    return MergeOutcome(
        None,
        head,
        "merge",
        commit,
        outcome.finished,
        outcome.note,
        target_branch=assessment.target,
        pushed=assessment.pushes,
    )
