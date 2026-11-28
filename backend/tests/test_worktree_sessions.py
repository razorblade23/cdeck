"""Sessions that run in their Task's Worktree."""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from test_parallel_sessions import switched_on, updated
from test_resume import resumed
from test_start import started
from test_tasks import make_task

from cdeck.session_host import ResumedConversation


def directory(host: FakeSessionHost) -> Path:
    """The directory the latest Session was launched in."""
    return Path(host.launches[-1].working_dir)


def run_once(client: TestClient, host: FakeSessionHost, task_id: int) -> Path:
    """Start a Session and let it end, returning where it ran."""
    started(client, task_id)
    host.end(task_id)
    return directory(host)


@pytest.fixture
def project(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    """A Project with Parallel Sessions on."""
    return switched_on(client, git, tmp_path)


def test_with_the_switch_on_a_start_runs_in_a_new_worktree_on_the_tasks_own_branch(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "Fix the Login: redirect!")

    started(client, task["id"])

    worktree = directory(session_host)
    assert worktree.is_dir()
    assert worktree == git.worktrees_directory / worktree.name  # not in the repository
    assert git.branch_of(worktree) == f"cdeck/{task['id']}-fix-the-login-redirect"
    assert git.head_of(worktree) == git.head_of(Path(project["working_dir"]))


@pytest.mark.parametrize(
    ("title", "slug"),
    [
        ("  Café déjà vu — 2.0  ", "-cafe-deja-vu-2-0"),
        ("a" * 39 + " bcd", "-" + "a" * 39),
        ("修复 !!!", ""),
    ],
    ids=["accents and punctuation", "long", "nothing in ASCII"],
)
def test_the_branch_of_a_worktree_is_named_after_the_task(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    title: str,
    slug: str,
) -> None:
    task = make_task(client, project["id"], title)

    started(client, task["id"])

    assert git.branch_of(directory(session_host)) == f"cdeck/{task['id']}{slug}"


def test_later_sessions_of_a_task_run_in_its_one_worktree_with_what_it_holds(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "first title")
    worktree = run_once(client, session_host, task["id"])
    (worktree / "uncommitted.txt").write_text("half done")
    client.patch(f"/api/tasks/{task['id']}", json={"title": "second title"})

    resumed(client, task["id"])
    assert directory(session_host) == worktree
    client.post(f"/api/tasks/{task['id']}/stop")
    resumed(client, task["id"])  # Stop, then Resume
    assert directory(session_host) == worktree
    session_host.end(task["id"])
    started(client, task["id"])

    assert directory(session_host) == worktree
    assert (worktree / "uncommitted.txt").read_text() == "half done"
    assert git.branch_of(worktree) == f"cdeck/{task['id']}-first-title"
    assert len(git.added) == 1


def test_each_task_gets_a_worktree_of_its_own(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    first = make_task(client, project["id"], "first")
    second = make_task(client, project["id"], "second")

    one = run_once(client, session_host, first["id"])
    other = run_once(client, session_host, second["id"])

    assert one != other
    assert git.branch_of(one) != git.branch_of(other)


def test_a_task_with_the_id_of_a_deleted_one_takes_over_nothing_of_it(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    old = make_task(client, project["id"], "same title")
    old_worktree = run_once(client, session_host, old["id"])
    old_branch = git.branch_of(old_worktree)
    (old_worktree / "kept.txt").write_text("old work")
    assert client.delete(f"/api/tasks/{old['id']}").status_code == 204
    new = make_task(client, project["id"], "same title")
    assert new["id"] == old["id"]

    new_worktree = run_once(client, session_host, new["id"])

    assert new_worktree != old_worktree
    assert git.branch_of(new_worktree) == f"{old_branch}-2"
    assert git.branch_of(old_worktree) == old_branch
    assert (old_worktree / "kept.txt").read_text() == "old work"


@pytest.mark.parametrize("resume_it", [False, True], ids=["Start", "Resume"])
def test_with_the_switch_off_a_task_with_a_worktree_keeps_using_it(
    client: TestClient, session_host: FakeSessionHost, project: dict, resume_it: bool
) -> None:
    task = make_task(client, project["id"])
    worktree = run_once(client, session_host, task["id"])
    updated(client, project["id"], parallel_sessions=False)

    (resumed if resume_it else started)(client, task["id"])

    assert directory(session_host) == worktree


def test_with_the_switch_off_no_worktree_is_made(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    updated(client, project["id"], parallel_sessions=False)
    task = make_task(client, project["id"])

    run_once(client, session_host, task["id"])
    assert session_host.launches[-1].working_dir == project["working_dir"]
    resumed(client, task["id"])

    assert session_host.launches[-1].working_dir == project["working_dir"]
    assert git.added == []


def test_resuming_a_conversation_begun_in_the_main_checkout_continues_it_in_a_worktree(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    updated(client, project["id"], parallel_sessions=False)
    task = make_task(client, project["id"])
    main_checkout = run_once(client, session_host, task["id"])
    begun = session_host.launches[-1].conversation.id
    (main_checkout / "uncommitted.txt").write_text("stays here")
    updated(client, project["id"], parallel_sessions=True)

    resumed(client, task["id"])

    worktree = directory(session_host)
    assert worktree == Path(git.added[0].path)
    assert session_host.launches[-1].conversation == ResumedConversation(begun)
    assert (main_checkout / "uncommitted.txt").read_text() == "stays here"
    assert not (worktree / "uncommitted.txt").exists()


def test_a_project_in_a_subfolder_runs_its_sessions_in_that_subfolder_of_the_worktree(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    repository = Path(project["working_dir"])
    git.commit_folder(repository, "apps/web")
    updated(client, project["id"], working_dir=str(repository / "apps" / "web"))
    task = make_task(client, project["id"])

    first = run_once(client, session_host, task["id"])
    resumed(client, task["id"])

    [made] = git.added
    assert first == directory(session_host) == Path(made.path) / "apps" / "web"


def test_starter_skills_are_still_listed_from_the_main_checkout(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"])
    started(client, task["id"])

    assert client.post(f"/api/projects/{project['id']}/skills").status_code == 200

    assert session_host.skill_listings[-1] == project["working_dir"]


def test_stop_it_and_continue_stops_the_other_session_only_once_the_worktree_is_made(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    holder = make_task(client, project["id"], "holder")
    wanted = make_task(client, project["id"], "wanted")
    started(client, holder["id"])
    running_during_add: list[list[int]] = []
    git.during_add = lambda: running_during_add.append(live_ids(session_host))

    started(client, wanted["id"], stop_other_session=True)

    assert running_during_add == [[holder["id"]]]
    assert live_ids(session_host) == [wanted["id"]]
    assert directory(session_host) == Path(git.added[-1].path)
    session_host.end(wanted["id"])
    resumed(client, wanted["id"])
    assert directory(session_host) == Path(git.added[-1].path)
    assert len(git.added) == 2
