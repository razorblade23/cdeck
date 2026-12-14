"""The real Session host's images: saved in cdeck's data directory, their paths pasted into the
Session, and removed once it ends. On a private tmux server, with a stand-in for `claude`.
"""

import logging
import stat
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_projects import make_project
from test_session_host import INTERACTIVE
from test_sync_timer import wait_until
from test_tasks import make_task
from test_terminal import terminal
from test_terminal_images import PNG, connection_name, query, upload
from tmux_server import Tmux, new, project_dir

from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.saved_files import SESSION_DIRECTORY, SavedFiles
from cdeck.session_host import SessionHostError, TmuxSessionHost

# The interactive stand-in, having asked for bracketed pastes as Claude Code does.
PASTEABLE = INTERACTIVE.replace("tty.setraw(0)\n", 'tty.setraw(0)\nos.write(1, b"\\x1b[?2004h")\n')


def pasted(path: Path) -> bytes:
    """What the stand-in reads when the path is pasted."""
    return b"\x1b[200~" + str(path).encode() + b"\x1b[201~"


def launch(tmux: Tmux, tmp_path: Path, task_id: int = 1, **options: object) -> TmuxSessionHost:
    """A host with a live Session for the Task, ready to be pasted into."""
    tmux.claude.write_text(PASTEABLE)
    host = tmux.host(**options)
    host.launch(task_id, str(project_dir(tmp_path, f"project-{task_id}")), new())
    # Once its screen shows what it printed after asking, tmux knows it asked.
    wait_until(lambda: "size " in tmux.run("capture-pane", "-p", "-t", f"=task-{task_id}:").stdout)
    return host


def typed(tmux: Tmux, expected: bytes) -> bytes:
    """What the stand-in has read, once that is at least as long as expected."""
    path = tmux.claude.parent / "typed"
    wait_until(lambda: path.exists() and path.stat().st_size >= len(expected))
    return path.read_bytes()


def images(directory: Path) -> list[Path]:
    return sorted(path for path in directory.rglob("*") if path.is_file())


def image_dir(tmux: Tmux) -> Path:
    return tmux.exchange_dir.parent / "images"


def test_the_images_path_arrives_in_the_session_as_one_paste_without_enter(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = launch(tmux, tmp_path)

    host.paste_image(1, "shot.png", PNG)

    [path] = images(image_dir(tmux))
    assert (path.name, path.read_bytes()) == ("shot.png", PNG)
    # The whole of what arrives: no Enter before, in or after the paste.
    assert typed(tmux, pasted(path)) == pasted(path)
    assert tmux.run("list-buffers").stdout == ""


def test_several_images_arrive_in_order_each_as_a_paste_of_its_own(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = launch(tmux, tmp_path)

    host.paste_image(1, "b.png", PNG)
    host.paste_image(1, "a.png", PNG)

    second, first = images(image_dir(tmux))
    expected = pasted(first) + pasted(second)
    assert typed(tmux, expected) == expected


def test_images_of_one_name_are_all_kept(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)
    contents = [PNG + b"1", PNG + b"2", PNG + b"3"]

    for content in contents:
        host.paste_image(1, "image.png", content)

    kept = images(image_dir(tmux))
    assert sorted(path.name for path in kept) == ["image-2.png", "image-3.png", "image.png"]
    assert sorted(path.read_bytes() for path in kept) == contents
    expected = b"".join(
        pasted(kept[0].with_name(name)) for name in ("image.png", "image-2.png", "image-3.png")
    )
    assert typed(tmux, expected) == expected


def test_images_are_readable_only_by_the_user(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    host.paste_image(1, "shot.png", PNG)

    for path in [image_dir(tmux), *image_dir(tmux).rglob("*")]:
        assert stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)


def test_images_are_kept_in_the_users_data_directory_and_not_the_projects(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    host = launch(tmux, tmp_path, exchange_dir=None)

    host.paste_image(1, "shot.png", PNG)

    [path] = images(tmp_path / "data" / "cdeck" / "images")
    assert typed(tmux, pasted(path)) == pasted(path)
    assert not list((tmp_path / "project-1").rglob("*.png"))


def test_the_path_goes_to_claudes_pane_whatever_the_user_is_doing_in_tmux(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = launch(tmux, tmp_path)
    claude_pane = tmux.run("display-message", "-p", "-t", "=task-1:", "#{pane_id}").stdout.strip()
    # Scrolled back in Claude's pane, then at work in another one beside it.
    assert tmux.run("copy-mode", "-t", claude_pane).returncode == 0
    assert tmux.run("split-window", "-t", claude_pane, "sleep", "30").returncode == 0

    host.paste_image(1, "shot.png", PNG)

    [path] = images(image_dir(tmux))
    assert typed(tmux, pasted(path)) == pasted(path)


def test_nothing_is_saved_for_a_task_without_a_live_session(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    with pytest.raises(SessionHostError):
        host.paste_image(2, "shot.png", PNG)

    assert images(image_dir(tmux)) == []


def test_an_image_that_cannot_be_saved_pastes_nothing(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)
    image_dir(tmux).write_text("in the way")

    with pytest.raises(SessionHostError, match="Could not save the image"):
        host.paste_image(1, "shot.png", PNG)

    assert (tmux.claude.parent / "typed").read_bytes() == b""


def exit_claude(tmux: Tmux, host: TmuxSessionHost) -> None:
    tmux.let_claude_exit()
    wait_until(lambda: not host.live_sessions())


def stop(tmux: Tmux, host: TmuxSessionHost) -> None:
    host.stop(1)


def kill_the_tmux_server(tmux: Tmux, host: TmuxSessionHost) -> None:
    tmux.run("kill-server")


@pytest.mark.parametrize("end", [exit_claude, stop, kill_the_tmux_server])
def test_a_sessions_images_are_removed_once_it_ends_and_not_before(
    tmux: Tmux, tmp_path: Path, end
) -> None:
    host = launch(tmux, tmp_path)
    host.paste_image(1, "shot.png", PNG)

    host.remove_ended_images()
    assert len(images(image_dir(tmux))) == 1

    end(tmux, host)
    # By a host made since, as after a restart of cdeck.
    tmux.host().remove_ended_images()

    assert list(image_dir(tmux).iterdir()) == []


def test_only_the_ended_sessions_images_are_removed(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)
    host.paste_image(1, "ends.png", PNG)
    host.stop(1)
    # A new Session of the same Task, and one of another.
    launch(tmux, tmp_path, task_id=2)
    host.launch(1, str(tmp_path / "project-1"), new())
    host.paste_image(1, "stays.png", PNG)
    host.paste_image(2, "also-stays.png", PNG)
    (image_dir(tmux) / "not-a-sessions").mkdir()

    host.remove_ended_images()

    assert sorted(path.name for path in images(image_dir(tmux))) == ["also-stays.png", "stays.png"]
    assert (image_dir(tmux) / "not-a-sessions").is_dir()


def test_images_that_cannot_be_removed_hold_up_no_others_and_are_logged_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    files = SavedFiles(str(tmp_path / "images"), SESSION_DIRECTORY, "image")
    # Two that are stuck, so that one is tried after a failure in whatever order they come.
    stuck = [Path(files.save(digit * 32, "stuck.png", PNG)) for digit in "ab"]
    removable = [Path(files.save(digit * 32, "shot.png", PNG)) for digit in "cdef"]
    for path in stuck:
        path.parent.chmod(0o500)  # nothing in it can be removed

    try:
        with caplog.at_level(logging.WARNING, logger="cdeck.saved_files"):
            for _ in range(2):
                with pytest.raises(SessionHostError, match="Could not remove saved images"):
                    files.remove_unkept(set)
        assert not any(path.parent.exists() for path in removable)
        assert all(path.exists() for path in stuck)
    finally:
        for path in stuck:
            path.parent.chmod(0o700)

    logged = sorted(record.getMessage() for record in caplog.records)
    assert len(logged) == 2
    for path, message in zip(stuck, logged, strict=True):
        assert path.parent.name in message

    files.remove_unkept(set)
    assert list((tmp_path / "images").iterdir()) == []


def test_no_images_are_removed_while_tmux_cannot_be_queried(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = launch(tmux, tmp_path)
    host.paste_image(1, "shot.png", PNG)

    with monkeypatch.context() as without_tmux, pytest.raises(SessionHostError):
        without_tmux.setenv("PATH", str(tmp_path / "nowhere"))
        host.remove_ended_images()

    assert len(images(image_dir(tmux))) == 1


def test_a_session_launched_by_an_earlier_version_takes_images_and_keeps_them(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = launch(tmux, tmp_path)
    # As one launched before Sessions had keys.
    assert tmux.run("set-option", "-pu", "-t", "=task-1:", "@cdeck_key").returncode == 0

    host.paste_image(1, "one.png", PNG)
    host.paste_image(1, "two.png", PNG)
    host.remove_ended_images()

    kept = images(image_dir(tmux))
    assert [path.name for path in kept] == ["one.png", "two.png"]
    assert kept[0].parent == kept[1].parent

    host.stop(1)
    host.remove_ended_images()
    assert images(image_dir(tmux)) == []


def test_through_the_app_an_upload_reaches_the_session_and_is_removed_after_it(
    tmux: Tmux, tmp_path: Path
) -> None:
    tmux.claude.write_text(PASTEABLE)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        session_watch_interval_seconds=0.05,
    )

    def app() -> TestClient:
        return TestClient(create_app(settings, github=FakeGitHub(), session_host=tmux.host()))

    with app() as client:
        project = make_project(client, tmp_path)
        task_id = make_task(client, project["id"], "a")["id"]
        tmux.host().launch(task_id, str(project_dir(tmp_path, "work")), new())
        wait_until(
            lambda: "size " in tmux.run("capture-pane", "-p", "-t", f"=task-{task_id}:").stdout
        )
        connection = connection_name()
        with terminal(client, task_id, query(connection)) as socket:
            # What the Session shows arrives only once the Terminal is joined.
            socket.receive_bytes()

            for _ in range(2):
                response = upload(client, task_id, connection, name="Screenshot from today.png")
                assert response.status_code == 204

        kept = images(image_dir(tmux))
        assert [path.name for path in kept] == [
            "Screenshot-from-today-2.png",
            "Screenshot-from-today.png",
        ]
        expected = pasted(kept[1]) + pasted(kept[0])
        assert typed(tmux, expected) == expected

    # The Session ends while cdeck is down.
    tmux.host().stop(task_id)
    assert len(images(image_dir(tmux))) == 2

    with app():
        wait_until(lambda: not images(image_dir(tmux)))
