"""The real Session host's files: saved for a Task in cdeck's data directory, their paths pasted
into its Session, and removed when no longer wanted. On a private tmux server, with a stand-in
for `claude`.
"""

import stat
from collections.abc import Collection
from pathlib import Path

import pytest
from test_session_images import images as files
from test_session_images import launch, typed
from tmux_server import Tmux

from cdeck.session_host import SessionHostError

SCOPE = "0" * 16
MINE, OLD, OTHER = f"{SCOPE}-1-2026", f"{SCOPE}-1-2025", f"{SCOPE}-2-2026"
ELSEWHERE = f"{'f' * 16}-1-2026"  # of another database


def file_dir(tmux: Tmux) -> Path:
    return tmux.exchange_dir.parent / "files"


def test_a_files_absolute_path_is_pasted_with_a_space_and_no_enter(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = launch(tmux, tmp_path)

    host.paste_file(1, MINE, "report.pdf", b"%PDF-1.7")

    path = file_dir(tmux) / MINE / "report.pdf"
    assert path.is_absolute()
    assert path.read_bytes() == b"%PDF-1.7"
    expected = b"\x1b[200~" + str(path).encode() + b" \x1b[201~"
    assert typed(tmux, expected) == expected


def test_files_are_readable_only_by_the_user_and_of_one_name_are_both_kept(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = launch(tmux, tmp_path)

    host.paste_file(1, MINE, "a.log", b"first")
    host.paste_file(1, MINE, "a.log", b"second")

    kept = files(file_dir(tmux))
    assert [(path.name, path.read_bytes()) for path in kept] == [
        ("a-2.log", b"second"),
        ("a.log", b"first"),
    ]
    assert [stat.S_IMODE(path.stat().st_mode) for path in kept] == [0o600, 0o600]
    for directory in (file_dir(tmux), file_dir(tmux) / MINE):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700


def test_no_file_is_saved_for_a_task_without_a_session(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    with pytest.raises(SessionHostError, match="no longer live"):
        host.paste_file(2, OTHER, "a.log", b"a")

    assert not file_dir(tmux).exists()


def test_only_the_files_not_wanted_are_removed(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)
    host.paste_file(1, MINE, "a.log", b"a")
    host.paste_file(1, OLD, "b.log", b"b")
    host.paste_file(1, ELSEWHERE, "c.log", b"c")
    (file_dir(tmux) / "not-a-tasks").mkdir()
    told: list[set[int]] = []

    def kept(live: Collection[int]) -> list[str]:
        told.append(set(live))
        return [MINE]

    # By a host made since, as after a restart of cdeck.
    tmux.host().remove_task_files(SCOPE, kept)

    assert told == [{1}]
    assert sorted(path.name for path in file_dir(tmux).iterdir()) == sorted(
        [MINE, ELSEWHERE, "not-a-tasks"]
    )


def test_no_files_are_removed_while_tmux_cannot_be_queried(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = launch(tmux, tmp_path)
    host.paste_file(1, MINE, "a.log", b"a")

    with monkeypatch.context() as without_tmux, pytest.raises(SessionHostError):
        without_tmux.setenv("PATH", str(tmp_path / "nowhere"))
        host.remove_task_files(SCOPE, lambda live: [])

    assert len(files(file_dir(tmux))) == 1


def test_a_file_is_saved_for_a_task_without_a_session_and_can_be_discarded(tmux: Tmux) -> None:
    host = tmux.host()
    assert host.files_directory(MINE) is None

    first, second = (host.save_file(MINE, "a.log", text) for text in (b"1", b"2"))

    assert host.files_directory(MINE) == str(file_dir(tmux) / MINE)
    assert host.files_directory(OLD) is None
    assert [Path(p).name for p in (first, second)] == ["a.log", "a-2.log"]
    assert stat.S_IMODE(Path(first).stat().st_mode) == 0o600

    host.discard_file(first)
    host.discard_file(first)  # gone already, as after a clean-up
    assert files(file_dir(tmux)) == [Path(second)]
