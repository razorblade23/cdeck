import re
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from cdeck.board import areas, kinds, routing
from cdeck.board.built_in_kinds import with_built_ins
from cdeck.board.errors import InvalidInput, NotFound, RuleViolation
from cdeck.board.models import Project, Task, utcnow
from cdeck.board.session_guards import holder_data, live_task_ids, session_holders
from cdeck.board.turns import project_turn
from cdeck.board.unlinking import unlink_all
from cdeck.board.workflow_listing import validation_context
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, deleted_by_hand
from cdeck.github import MERGE_METHODS
from cdeck.session_host import SessionHost
from cdeck.workflows import files
from cdeck.workflows.cancelling import project_has_unfinished_run
from cdeck.workflows.occupancy import project_has_stopping_step
from cdeck.workflows.read_paths import ReadPathPolicy

GITHUB_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")
NO_REPO_FOR_MERGING = (
    "This Project has no GitHub repo, so no Merge method applies and a Run can't merge."
)


def _clean_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise InvalidInput("name_empty", "A Project needs a name.")
    return name


def _check_working_dir(working_dir: str) -> str:
    path = Path(working_dir)
    if not path.is_absolute() or not path.is_dir():
        raise InvalidInput(
            "working_dir_invalid",
            "The working directory must be an absolute path to an existing directory.",
        )
    return working_dir


def _check_github_repo(github_repo: str | None) -> str | None:
    if github_repo is not None and not GITHUB_REPO.fullmatch(github_repo):
        raise InvalidInput("github_repo_invalid", "The GitHub repo must look like owner/name.")
    return github_repo


def _check_colour(colour: str) -> str:
    if not COLOUR.fullmatch(colour):
        raise InvalidInput("colour_invalid", "The colour must look like #rrggbb.")
    return colour.lower()


def _ensure_name_free(session: Session, name: str, own_id: int | None = None) -> None:
    existing = session.exec(select(Project).where(Project.name == name)).first()
    if existing is not None and existing.id != own_id:
        raise InvalidInput("name_taken", f"A Project named {name!r} already exists.")


def _ensure_repo_free(session: Session, repo: str | None) -> None:
    """A repo belongs to at most one Project, archived or not, whatever its capitalisation."""
    if repo is None:
        return
    owner = next((p for p in session.exec(select(Project)) if same_repo(p.github_repo, repo)), None)
    if owner is not None:
        raise InvalidInput(
            "github_repo_taken", f"The Project {owner.name!r} already uses the repo {repo}."
        )


def list_projects(session: Session, archived: bool = False) -> list[Project]:
    query = select(Project).where(Project.archived == archived).order_by(col(Project.name))
    return list(session.exec(query))


def get_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFound("project_not_found", f"Project {project_id} does not exist.")
    return project


def _commit(session: Session, project: Project) -> Project:
    try:
        session.commit()
    except IntegrityError:  # lost a race on the unique name
        session.rollback()
        raise InvalidInput("name_taken", "A Project with that name already exists.") from None
    session.refresh(project)
    return project


def create_project(
    session: Session,
    name: str,
    working_dir: str,
    github_repo: str | None = None,
    on_new_repo: Callable[[int], object] | None = None,
) -> Project:
    """Create a Project. `on_new_repo` is called with its id once saved, if it has a repo."""
    lock_out_other_changes(session)  # the name and repo must still be free when saved
    name = _clean_name(name)
    _ensure_name_free(session, name)
    working_dir = _check_working_dir(working_dir)
    github_repo = _check_github_repo(github_repo)
    _ensure_repo_free(session, github_repo)
    project = Project(name=name, working_dir=working_dir, github_repo=github_repo)
    session.add(project)
    project = _commit(session, project)
    if on_new_repo is not None and project.github_repo is not None:
        on_new_repo(project.id)
    return project


def same_repo(one: str | None, other: str | None) -> bool:
    """Whether two repo values name the same repo; capitalisation alone is not a change."""
    return (one or "").casefold() == (other or "").casefold()


def _ensure_git_repository(git: Git, working_dir: str) -> None:
    """Refuse a working directory that Parallel Sessions can't be on with."""
    try:
        git.check_repository(working_dir)
    except GitError as error:
        raise InvalidInput(
            "not_git_repository",
            "A working directory outside a git repository needs Parallel Sessions switched off: "
            f"{error}",
        ) from error


def parallel_sessions_unavailable(session: Session, git: Git, project_id: int) -> str | None:
    """Why Parallel Sessions can't be turned on for the Project; None if it can."""
    working_dir = get_project(session, project_id).working_dir
    session.commit()  # no transaction stays open while git is asked
    try:
        git.check_repository(working_dir)
    except GitError as error:
        return str(error)
    return None


def update_project(
    session: Session,
    git: Git,
    project_id: int,
    changes: dict[str, Any],
    on_new_repo: Callable[[int], object] | None = None,
) -> Project:
    """Apply only the fields present in `changes` (name, working_dir, github_repo,
    parallel_sessions, colour, merge_method, merge_without_you,
    wait_for_checks, kinds, areas, tracks, triage_workflow). `kinds` and `areas` are each the
    whole list of the Project's Kinds or Areas, as `{name, description}`, replacing the old.
    `tracks` is the whole list of the Project's Tracks (`board.routing`), checked against the
    Kinds and Areas the Project will have once the change is saved.
    `triage_workflow` is the Workflow file's id picked for Triage, or None to clear it.

    Parallel Sessions can be on only with a working directory in a git repository, which is looked
    into as the switch is turned on, or the directory changed while it is on. Sessions are left
    as they are.

    The working directory can be changed only while the Project has no Worktree, one deleted by
    hand not counting, and no Session is being opened in it. Such a change forgets the deleted
    Worktrees, and, if git confirms it is to another repository, the branches of the Project's
    Tasks.
    Once it is saved, git's registrations of the forgotten Worktrees are removed where they can be.

    `on_new_repo` is called with the Project's id once saved, if its repo was set or changed.
    """
    with ExitStack() as held:
        # The turn, if it is to be held, is taken before the write lock.
        holding = _changes_working_dir(get_project(session, project_id), changes)
        if holding:
            held.enter_context(project_turn(project_id, wait=False))
        session.rollback()  # the lock is taken in a transaction of its own
        lock_out_other_changes(session)  # a Sync or link must not add to what is unlinked
        project = get_project(session, project_id)
        old_repo = project.github_repo
        forgotten: list[str] = []  # the paths of Worktrees deleted by hand
        colour = _check_colour(changes["colour"]) if "colour" in changes else None
        if _changes_working_dir(project, changes):
            ensure_no_unfinished_run(session, project_id, "change the working directory of")
            if not holding:  # another edit changed it between the two readings
                held.enter_context(project_turn(project_id, wait=False))
            # Before anything else is changed, which the queries here would flush.
            working_dir = _check_working_dir(changes["working_dir"])
            forgotten = _forget_worktrees(session, project_id)
            _forget_other_branches(session, git, project, working_dir)
        if "github_repo" in changes:  # first: its queries must not flush an unchecked name
            _set_repo(session, project, _check_github_repo(changes["github_repo"]))
        if "name" in changes:
            name = _clean_name(changes["name"])
            _ensure_name_free(session, name, own_id=project.id)
            project.name = name
        old_working_dir, was_parallel = project.working_dir, project.parallel_sessions
        if "working_dir" in changes:
            project.working_dir = _check_working_dir(changes["working_dir"])
        if colour is not None:
            project.colour = colour
        if "parallel_sessions" in changes:
            project.parallel_sessions = changes["parallel_sessions"]
        if "merge_method" in changes:
            method = changes["merge_method"]
            if method not in MERGE_METHODS:
                raise InvalidInput(
                    "merge_method_unknown",
                    f"{method!r} is not a merge method: use merge, squash or rebase.",
                )
            if project.github_repo is None:
                raise InvalidInput("project_without_repo", NO_REPO_FOR_MERGING)
            project.merge_method = method
        if "merge_without_you" in changes:
            if changes["merge_without_you"] and project.github_repo is None:
                raise InvalidInput("project_without_repo", NO_REPO_FOR_MERGING)
            project.merge_without_you = changes["merge_without_you"]
        if "wait_for_checks" in changes:
            if project.github_repo is None:
                raise InvalidInput("project_without_repo", NO_REPO_FOR_MERGING)
            project.wait_for_checks = changes["wait_for_checks"]
        if "tracks" in changes:
            rules = checked_lists(project, changes).tracks
            project.tracks = routing.rules_to_json(rules)
            project.track_pick_warning = None  # the picks were looked at again
        if "kinds" in changes:
            kinds.save(session, project, changes["kinds"])
        if "areas" in changes:
            areas.save(session, project, changes["areas"])
        if "triage_workflow" in changes:
            project.triage_workflow = changes["triage_workflow"]
            project.track_pick_warning = None  # the picks were looked at again
        if project.parallel_sessions and (
            not was_parallel or project.working_dir != old_working_dir
        ):
            _ensure_git_repository(git, project.working_dir)
        project.updated_at = utcnow()
        session.add(project)
        project = _commit(session, project)
        # Only now that nothing can refuse the change, and with the write lock given up. While
        # the paths are still known: git would hold the Tasks' branches as checked out there.
        for path in forgotten:
            git.unregister_deleted_worktree(old_working_dir, path)
        repo = project.github_repo
        if on_new_repo is not None and repo is not None and not same_repo(old_repo, repo):
            on_new_repo(project.id)
    return project


@dataclass(frozen=True)
class Lists:
    """A Project's Kinds (in their stored form), Areas and Tracks."""

    kinds: list[dict[str, Any]]
    areas: list[dict[str, str]]
    tracks: list[routing.TrackRule]


def checked_lists(project: Project, changes: dict[str, Any]) -> Lists:
    """The three lists the Project will have once `changes` is saved, a list left out being the
    one it has, checked against each other. Raises for a list that can't be saved. Whether a
    dropped Kind or Area is in use is not asked here.
    """
    kept_kinds, kept_areas = _kinds_after(project, changes), _areas_after(project, changes)
    rules = (
        routing.rules_from_json(changes["tracks"]) if "tracks" in changes else project.track_rules
    )
    routing.validate_tracks(rules, _kind_names(kept_kinds), _area_names(kept_areas))
    return Lists(kept_kinds, kept_areas, rules)


def _kinds_after(project: Project, changes: dict[str, Any]) -> list[dict[str, Any]]:
    """The Kinds, as they are stored, that the Project will have once `changes` is saved. Raises
    for a list that can't be saved.
    """
    return kinds.checked(changes["kinds"]) if "kinds" in changes else project.stored_kinds


def _areas_after(project: Project, changes: dict[str, Any]) -> list[dict[str, str]]:
    """As `_kinds_after`, for the Areas."""
    return areas.checked(changes["areas"]) if "areas" in changes else project.areas


def _kind_names(stored: list[dict[str, Any]]) -> tuple[str, ...]:
    return tuple(kind["name"] for kind in with_built_ins(stored))


def _area_names(kept: list[dict[str, str]]) -> tuple[str, ...]:
    return tuple(area["name"] for area in kept)


def check_picks(
    session: Session, project_id: int, changes: dict[str, Any], read_paths: ReadPathPolicy
) -> None:
    """Refuse a Workflow that `changes` picks anew (`changed_picks`) and that is no valid file
    naming the Project, as the file stands now and with the Kinds and Areas the Project will have.
    (A pick is read again whenever a Run would begin, as the file may change after it is saved.)
    """
    project = get_project(session, project_id)
    for refusal in pick_refusals(session, project, changes, read_paths):
        raise refusal


def pick_refusals(
    session: Session, project: Project, changes: dict[str, Any], read_paths: ReadPathPolicy
) -> Iterator[InvalidInput]:
    """A refusal for each pick that `check_picks` would refuse."""
    picks = changed_picks(project, changes)
    if not picks:
        return
    context = validation_context(session, read_paths)
    context = replace(
        context,
        kind_names={
            **context.kind_names,
            project.name: _kind_names(_kinds_after(project, changes)),
        },
        area_names={
            **context.area_names,
            project.name: _area_names(_areas_after(project, changes)),
        },
    )
    for key, workflow_id in picks.items():
        if workflow_id is None or workflow_id == routing.HUMAN:
            continue
        workflow = files.read(workflow_id, context)
        if workflow is None or not workflow.names_project(project.name) or workflow.error:
            yield InvalidInput(
                "track_pick_invalid",
                f"{workflow_id!r} is not a valid Workflow that names {project.name}, "
                f"so it can't be picked for {pick_label(key)}.",
            )


def pick_label(key: str) -> str:
    """How a pick is named in a sentence: "Triage" or "the small Track"."""
    return "Triage" if key == "triage" else f"the {key} Track"


def changed_picks(project: Project, changes: dict[str, Any]) -> dict[str, str | None]:
    """The Workflow picks that the changes would make anew: Triage's, and each Track whose
    Workflow differs from the Project's now, so that one that went invalid is not refused again.
    """
    picks: dict[str, str | None] = {}
    if "triage_workflow" in changes and changes["triage_workflow"] != project.triage_workflow:
        picks["triage"] = changes["triage_workflow"]
    old = {rule["name"]: rule.get("workflow") for rule in project.tracks}
    for rule in changes.get("tracks") or []:
        if rule.get("workflow") and old.get(rule["name"]) != rule["workflow"]:
            picks[rule["name"]] = rule["workflow"]
    return picks


def forget_picks_of(session: Session, file_id: str, now_called: str | None) -> None:
    """A Workflow file was renamed (to `now_called`) or deleted (None) through the web: empty
    every pick naming it, so none points at nothing, and leave a warning on each Project.
    """
    what = "was deleted" if now_called is None else f"was renamed to {now_called!r}"
    for project in session.exec(select(Project).order_by(col(Project.id))):
        named = []
        if project.triage_workflow == file_id:
            project.triage_workflow = None
            named.append("triage")
        emptied = [
            {**rule, "workflow": ""} if rule["workflow"] == file_id else rule
            for rule in project.tracks
        ]
        named += [r["name"] for r, e in zip(project.tracks, emptied, strict=True) if r != e]
        if not named:
            continue
        project.tracks = emptied  # a new list, so that the change is saved
        cleared = [pick_label(key) for key in named]
        warning = (
            f"The Workflow {file_id!r} {what}, so its pick for {', '.join(cleared)} was cleared."
        )
        project.track_pick_warning = (
            warning
            if project.track_pick_warning is None
            else f"{project.track_pick_warning}\n{warning}"
        )
        project.updated_at = utcnow()
        session.add(project)
    session.commit()


def _changes_working_dir(project: Project, changes: dict[str, Any]) -> bool:
    return "working_dir" in changes and changes["working_dir"] != project.working_dir


def _forget_worktrees(session: Session, project_id: int) -> list[str]:
    """Forget the Project's Worktrees that were deleted by hand, and return their paths, refusing
    if any other is left: those are of the working directory the Project has.
    """
    query = select(Task).where(Task.project_id == project_id, col(Task.worktree_path).is_not(None))
    tasks = list(session.exec(query.order_by(col(Task.id))))
    for task in tasks:
        if not deleted_by_hand(task.worktree_path):
            raise RuleViolation(
                "project_has_worktrees",
                "The working directory can't be changed while the Project has Worktrees: the Task "
                f"{task.title!r} has one at {task.worktree_path}.",
                project_id=project_id,
                task_id=task.id,
            )
    paths = [task.worktree_path for task in tasks]
    for task in tasks:
        task.worktree_path = None
        session.add(task)
    return paths


def _forget_other_branches(session: Session, git: Git, project: Project, new_dir: str) -> None:
    """Forget the branches of the Project's Tasks if git confirms that the new working directory
    is in another repository than the one it has: they are not of that one. Should git not tell,
    they are kept, as a later Worktree uses its Task's branch only if the repository has it. git
    keeps them all.
    """
    query = select(Task).where(
        Task.project_id == project.id, col(Task.worktree_branch).is_not(None)
    )
    tasks = list(session.exec(query))
    if not tasks or not git.different_repositories(project.working_dir, new_dir):
        return
    for task in tasks:
        task.worktree_branch = None
        session.add(task)


def _set_repo(session: Session, project: Project, repo: str | None) -> None:
    """Store the Project's repo. A change unlinks the old one: Linked Tasks become Local Tasks,
    and the dismissals and Sync status are forgotten. Capitalisation alone is not a change.
    """
    if not same_repo(project.github_repo, repo):
        _ensure_repo_free(session, repo)
        unlink_all(session, project.id)
        project.last_synced_at = None
        project.last_sync_error = None
    project.github_repo = repo


def ensure_not_archived(project: Project) -> None:
    """Archived Projects are frozen: Tasks can't be created or moved in them."""
    if project.archived:
        raise RuleViolation(
            "project_archived", f"Project {project.name!r} is archived.", project_id=project.id
        )


def require_repo(project: Project) -> str:
    """The Project's GitHub repo, refusing a Project without one."""
    if project.github_repo is None:
        raise RuleViolation(
            "project_without_repo",
            f"Project {project.name!r} has no GitHub repo.",
            project_id=project.id,
        )
    return project.github_repo


def ensure_no_live_session(
    session: Session, host: SessionHost, project_id: int, what: str = "archiving"
) -> None:
    """Refuse while a Task of the Project has a live Session. `what` as in "before archiving"."""
    holders = session_holders(session, project_id, live_task_ids(host))
    if holders:
        holder = holders[0]
        raise RuleViolation(
            "project_has_session",
            f"The Task {holder.title!r} has a live Session. Stop it before {what} the Project.",
            **holder_data(holder),
            attach_command=host.attach_command(holder.id),
        )


def ensure_no_unfinished_run(session: Session, project_id: int, what: str) -> None:
    """Refuse `what` (as in "archive") while a Run of the Project is unfinished, or the Agent
    step of a cancelled one is still stopping.
    """
    if project_has_unfinished_run(session, project_id):
        message = (
            "A Run of a Workflow on one of the Project's Tasks is unfinished. Cancel it, or wait "
            f"for it to end, before you {what} the Project."
        )
    elif project_has_stopping_step(session, project_id):
        message = (
            "A cancelled Agent step in this Project is still stopping. Wait until it has before "
            f"you {what} the Project."
        )
    else:
        return
    raise RuleViolation("project_has_run", message, project_id=project_id)


def archive_project(session: Session, host: SessionHost, project_id: int) -> Project:
    """Archive a Project, which freezes it: nothing of it may be in Now or have a live Session."""
    lock_out_other_changes(session)  # no Task may enter Now or be Started before it is saved
    project = get_project(session, project_id)
    if project.archived:
        return project
    in_now = session.exec(
        select(Task.id).where(Task.project_id == project_id, Task.column == "now")
    ).first()
    if in_now is not None:
        raise RuleViolation(
            "project_has_task_in_now",
            "Move the Project's Tasks out of Now before archiving it.",
            project_id=project_id,
        )
    ensure_no_live_session(session, host, project_id)
    ensure_no_unfinished_run(session, project_id, "archive")
    project.archived = True
    project.updated_at = utcnow()
    session.add(project)
    return _commit(session, project)


def unarchive_project(session: Session, project_id: int) -> Project:
    project = get_project(session, project_id)
    if project.archived:
        project.archived = False
        project.updated_at = utcnow()
        session.add(project)
        session.commit()
        session.refresh(project)
    return project
