"""Sessions that run in their Task's Worktree."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, moved
from httpx2 import Response
from test_parallel_sessions import switched_on, updated
from test_resume import resume, resumed
from test_start import start, started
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


@pytest.mark.parametrize("stopping", [False, True], ids=["plain", "Stop it and continue"])
@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_with_the_switch_on_several_tasks_have_sessions_at_once_each_in_its_own_worktree(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    request_: Callable[..., Response],
    stopping: bool,
) -> None:
    holder = make_task(client, project["id"], "holder")
    wanted = make_task(client, project["id"], "wanted")
    run_once(client, session_host, wanted["id"])  # so that there is something to Resume
    started(client, holder["id"])
    holders_directory = directory(session_host)

    response = request_(client, wanted["id"], stop_other_session=stopping)

    assert response.status_code == 200, response.text
    assert live_ids(session_host) == sorted([holder["id"], wanted["id"]])
    assert directory(session_host) != holders_directory
    assert git.branch_of(directory(session_host)) != git.branch_of(holders_directory)


def test_a_session_left_in_the_main_checkout_runs_on_beside_one_in_a_worktree(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    updated(client, project["id"], parallel_sessions=False)
    before = make_task(client, project["id"], "before")
    started(client, before["id"])
    updated(client, project["id"], parallel_sessions=True)
    after = make_task(client, project["id"], "after")

    started(client, after["id"])

    assert live_ids(session_host) == [before["id"], after["id"]]
    main_checkout, worktree = (launch.working_dir for launch in session_host.launches)
    assert main_checkout == project["working_dir"]
    assert worktree != main_checkout


def test_with_the_switch_on_the_number_of_live_sessions_is_not_capped(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    tasks = [make_task(client, project["id"], title) for title in ("a", "b", "c", "d", "e")]
    for task in tasks:
        started(client, task["id"])
        moved(client, task["id"], "next")  # out of the way of the WIP limit

    assert live_ids(session_host) == [task["id"] for task in tasks]


def test_with_the_switch_on_a_full_now_still_asks_for_a_swap(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    first, second, third = (
        make_task(client, project["id"], title) for title in ("first", "second", "third")
    )
    started(client, first["id"])
    started(client, second["id"])

    refusal = start(client, third["id"])

    assert (refusal.status_code, refusal.json()["reason"]) == (409, "wip_limit_reached")
    started(client, third["id"], swap_out_task_id=first["id"], swap_destination="next")
    assert live_ids(session_host) == [first["id"], second["id"], third["id"]]


@pytest.mark.parametrize("worktrees", [False, True], ids=["main checkout", "Worktrees"])
@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_with_the_switch_off_a_project_with_a_session_refuses_another(
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    request_: Callable[..., Response],
    worktrees: bool,
) -> None:
    holder = make_task(client, project["id"], "holder")
    wanted = make_task(client, project["id"], "wanted")
    updated(client, project["id"], parallel_sessions=worktrees)
    run_once(client, session_host, wanted["id"])  # which gives it its Worktree, if any
    started(client, holder["id"])
    updated(client, project["id"], parallel_sessions=False)

    refusal = request_(client, wanted["id"])

    assert (refusal.status_code, refusal.json()["reason"]) == (409, "project_busy")
    assert refusal.json()["holding_task_id"] == holder["id"]
    assert live_ids(session_host) == [holder["id"]]


def test_switched_off_stop_it_and_continue_stops_every_session_of_the_project(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    first, second, wanted = (
        make_task(client, project["id"], title) for title in ("first", "second", "wanted")
    )
    started(client, first["id"])
    started(client, second["id"])
    moved(client, second["id"], "next")
    updated(client, project["id"], parallel_sessions=False)
    assert live_ids(session_host) == [first["id"], second["id"]]  # switching off stops none
    at_launch: list[list[int]] = []
    session_host.during_open = lambda: at_launch.append(live_ids(session_host))

    started(client, wanted["id"], stop_other_session=True)

    assert at_launch == [[wanted["id"]]]
    assert live_ids(session_host) == [wanted["id"]]
