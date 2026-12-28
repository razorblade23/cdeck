"""Typing a prompt into a live Session: pasted and submitted, with a half-typed draft stashed.
Against the real Session host on a private tmux server, with a stand-in for `claude`.
"""

import threading
from collections.abc import Callable
from itertools import count
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost, TypedPrompt
from test_session_host import INTERACTIVE
from test_session_images import PASTEABLE, launch, typed
from test_sync_timer import wait_until
from tmux_server import Tmux, new, project_dir

from cdeck import session_host
from cdeck.agents.claude_code.launching import ClaudeCodeLauncher
from cdeck.agents.codex.launching import CodexLauncher
from cdeck.session_host import SessionHostError, TmuxSessionHost

STASH = ("C-s",)
BORDER = "─" * 40

# The stand-in, showing at its start what Claude Code shows while it holds a stashed draft, until
# the file `redraw` appears beside it.
STASHING = PASTEABLE.replace(
    "show_size()\n",
    f'show_size()\nsay("{" " * 20}draft stashed")\nsay("{BORDER}")\nsay("\\u276f ")\n',
    1,
).replace(
    '    while not (here / "exit").exists():\n',
    '    while not (here / "exit").exists():\n'
    '        if (here / "redraw").exists():\n'
    '            os.write(1, b"\\x1b[2J\\x1b[H")\n'
    '            (here / "redraw").unlink()\n',
)

# The stand-in, exiting as soon as it reads anything, as an Agent that ends while being typed into.
EXITING = INTERACTIVE.replace(
    "typed.write(os.read(0, 65536))", "typed.write(os.read(0, 65536))\n            break"
)


def paste(text: str) -> bytes:
    """What the stand-in reads when the text is pasted, a new line arriving as a return."""
    return b"\x1b[200~" + text.replace("\n", "\r").encode() + b"\x1b[201~"


def prompt(text: str, *, stashed: bool = False) -> bytes:
    """What the stand-in reads when the text is typed as a prompt."""
    return (b"\x13" if stashed else b"") + paste(text) + b"\r"


def read_so_far(tmux: Tmux) -> bytes:
    path = tmux.claude.parent / "typed"
    return path.read_bytes() if path.exists() else b""


def running(tmux: Tmux, tmp_path: Path, program: str) -> TmuxSessionHost:
    """A host with a live Session for Task 1, running this stand-in."""
    tmux.claude.write_text(program)
    tmux.config.write_text("set -g status off\n")
    host = tmux.host()
    host.launch(1, str(project_dir(tmp_path)), new())
    wait_until((tmux.claude.parent / "typed").exists)
    return host


def stashing_session(tmux: Tmux, tmp_path: Path) -> TmuxSessionHost:
    """A host with a live Session whose screen says that a draft is stashed."""
    host = running(tmux, tmp_path, STASHING)
    wait_until(lambda: "draft stashed" in screen(tmux))
    return host


def screen(tmux: Tmux) -> str:
    return tmux.run("capture-pane", "-p", "-t", "=task-1:").stdout


def test_the_text_is_pasted_and_then_submitted(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    host.type_prompt(1, "say ok")

    assert typed(tmux, prompt("say ok")) == prompt("say ok")
    assert tmux.run("list-buffers").stdout == ""


def test_the_stash_keys_are_pressed_before_the_paste(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    host.type_prompt(1, "say ok", STASH)

    assert typed(tmux, prompt("say ok", stashed=True)) == prompt("say ok", stashed=True)


@pytest.mark.parametrize(
    "text",
    [
        "# Continuation Note\n\n- a step; with 'quotes' and \"more\" é ─\n\n\tindented\n",
        "-t looks like an option",
        "a line of a very long Note\n" * 8000,  # more than one argument may hold
        "é" * 200_000,  # as many characters as a Note may hold
    ],
    ids=["several lines", "dash", "long", "as long as a Note"],
)
def test_a_text_of_any_shape_arrives_whole_as_one_prompt(
    tmux: Tmux, tmp_path: Path, text: str
) -> None:
    host = launch(tmux, tmp_path)

    host.type_prompt(1, text, STASH)

    expected = prompt(text, stashed=True)
    assert typed(tmux, expected) == expected


def test_nothing_in_the_text_can_end_the_paste_early(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    host.type_prompt(1, "one\x1b[201~\r\ntwo\x9b201~\rthree")

    expected = prompt("one[201~\ntwo201~\nthree")
    assert typed(tmux, expected) == expected


@pytest.mark.parametrize("stash_keys", [(), STASH])
def test_a_pane_that_is_scrolled_back_is_typed_into(
    tmux: Tmux, tmp_path: Path, stash_keys: tuple[str, ...]
) -> None:
    host = launch(tmux, tmp_path)
    tmux.run("copy-mode", "-t", "=task-1:")

    host.type_prompt(1, "say ok", stash_keys)

    expected = prompt("say ok", stashed=bool(stash_keys))
    assert typed(tmux, expected) == expected
    assert tmux.run("display-message", "-p", "-t", "=task-1:", "#{pane_in_mode}").stdout == "0\n"


def test_a_pane_the_user_has_moved_is_typed_into(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)
    tmux.run("new-session", "-d", "-s", "mine", "sleep 60")
    tmux.run("move-window", "-s", "=task-1:", "-t", "=mine:")
    assert "task-1" not in tmux.session_names()

    host.type_prompt(1, "say ok", STASH)

    assert typed(tmux, prompt("say ok", stashed=True)) == prompt("say ok", stashed=True)


def ask_for_input(tmux: Tmux) -> None:
    """Have the Agent report that it needs input, as its hook does."""
    tmux.run("set-option", "-p", "-t", "=task-1:", "@cdeck_state", "needs_input:1.0")


@pytest.mark.parametrize("stash_keys", [(), STASH])
def test_nothing_is_typed_while_the_agent_needs_input(
    tmux: Tmux, tmp_path: Path, stash_keys: tuple[str, ...]
) -> None:
    host = launch(tmux, tmp_path)
    ask_for_input(tmux)

    with pytest.raises(SessionHostError, match="asked for your input"):
        host.type_prompt(1, "say ok", stash_keys)

    assert read_so_far(tmux) == b""
    assert tmux.run("list-buffers").stdout == ""


def test_an_agent_that_asks_once_a_draft_is_stashed_gets_no_text(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_host, "STASH_SECONDS", 1)
    host = launch(tmux, tmp_path)

    def ask() -> None:
        wait_until(lambda: read_so_far(tmux) == b"\x13")
        ask_for_input(tmux)

    asking = threading.Thread(target=ask)
    asking.start()
    with pytest.raises(SessionHostError, match="typed nothing.*is stashed"):
        host.type_prompt(1, "say ok", STASH)
    asking.join()

    assert read_so_far(tmux) == b"\x13"
    assert tmux.run("list-buffers").stdout == ""


def test_an_agent_that_asks_once_the_text_is_pasted_gets_no_enter(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_host, "SUBMIT_SECONDS", 1)
    host = launch(tmux, tmp_path)

    def ask() -> None:
        wait_until(lambda: read_so_far(tmux).endswith(b"\x1b[201~"))
        ask_for_input(tmux)

    asking = threading.Thread(target=ask)
    asking.start()
    with pytest.raises(SessionHostError, match="didn't send what it had pasted.*delete it there"):
        host.type_prompt(1, "say ok", STASH)
    asking.join()

    assert read_so_far(tmux) == prompt("say ok", stashed=True).removesuffix(b"\r")


def test_an_ended_session_is_not_typed_into(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)
    tmux.let_claude_exit()
    wait_until(lambda: not host.live_sessions())

    with pytest.raises(SessionHostError, match="The Session is no longer live."):
        host.type_prompt(1, "say ok", STASH)


def test_a_session_that_ends_while_being_typed_into_is_said_to_have_ended(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = running(tmux, tmp_path, EXITING)

    with pytest.raises(SessionHostError, match="The Session is no longer live."):
        host.type_prompt(1, "say ok", STASH)


def test_nothing_is_typed_while_the_agent_holds_a_stashed_draft(tmux: Tmux, tmp_path: Path) -> None:
    host = stashing_session(tmux, tmp_path)

    with pytest.raises(SessionHostError, match="A draft is stashed"):
        host.type_prompt(1, "say ok", STASH)

    assert read_so_far(tmux) == b""


def test_a_notice_off_the_screen_for_a_moment_still_keeps_the_draft(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = stashing_session(tmux, tmp_path)
    shows, looks = ClaudeCodeLauncher.shows_stashed_draft, count()
    # As when a viewer makes the pane smaller: the Agent has to draw the notice again.
    monkeypatch.setattr(
        ClaudeCodeLauncher,
        "shows_stashed_draft",
        lambda self, screen: next(looks) >= 2 and shows(self, screen),
    )

    with pytest.raises(SessionHostError, match="A draft is stashed"):
        host.type_prompt(1, "say ok", STASH)

    assert read_so_far(tmux) == b""


def test_without_stash_keys_a_stashed_draft_is_no_hindrance(tmux: Tmux, tmp_path: Path) -> None:
    host = stashing_session(tmux, tmp_path)

    host.type_prompt(1, "say ok")

    assert typed(tmux, prompt("say ok")) == prompt("say ok")


def test_a_notice_of_a_stashed_draft_that_goes_at_once_is_waited_out(
    tmux: Tmux, tmp_path: Path
) -> None:
    host = stashing_session(tmux, tmp_path)
    redraw = threading.Timer(0.2, (tmux.claude.parent / "redraw").touch)
    redraw.start()

    host.type_prompt(1, "say ok", STASH)

    redraw.join()
    assert typed(tmux, prompt("say ok", stashed=True)) == prompt("say ok", stashed=True)


def test_a_pane_too_narrow_to_read_is_not_typed_into(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)
    tmux.run("resize-window", "-t", "=task-1:", "-x", "25")

    with pytest.raises(SessionHostError, match="too narrow"):
        host.type_prompt(1, "say ok", STASH)

    assert read_so_far(tmux) == b""


def meanwhile(tmux: Tmux, host: TmuxSessionHost, other: Callable[[], None]) -> None:
    """Type a prompt, and do `other` between its paste and its Enter."""
    first = threading.Thread(target=host.type_prompt, args=(1, "first", STASH))
    first.start()
    wait_until(lambda: b"\x1b[201~" in read_so_far(tmux))
    other()
    first.join(timeout=10)


def test_two_prompts_typed_at_once_do_not_interleave(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    meanwhile(tmux, host, lambda: host.type_prompt(1, "second", STASH))

    expected = prompt("first", stashed=True) + prompt("second", stashed=True)
    assert typed(tmux, expected) == expected


def test_an_image_pasted_at_once_is_not_part_of_the_prompt(tmux: Tmux, tmp_path: Path) -> None:
    host = launch(tmux, tmp_path)

    meanwhile(tmux, host, lambda: host.paste_image(1, "shot.png", b"png"))

    before = prompt("first", stashed=True)
    wait_until(lambda: read_so_far(tmux).endswith(b"shot.png\x1b[201~"))
    assert read_so_far(tmux).startswith(before + b"\x1b[200~")


def test_claude_code_tells_a_stashed_draft_from_its_screen() -> None:
    # As Claude Code 2.1.358 drew it: beside another notice, and on a pane 30 columns wide.
    claude = ClaudeCodeLauncher(claude_args="")
    for notice in (
        "draft stashed",
        "ctrl+y to paste deleted text · draft stashed",
        "  ctrl+y to… · draft stashed",
    ):
        assert claude.shows_stashed_draft(f"● ok\n{notice}\n{BORDER}\n❯ \n{BORDER}\n")
    for seen in (
        f"● ok\n     draft restored\n{BORDER}\n❯ \n{BORDER}\n",
        f"❯ what does draft stashed mean?\n● ok\n\n{BORDER}\n❯ \n{BORDER}\n",
    ):
        assert not claude.shows_stashed_draft(seen)
    assert not CodexLauncher().shows_stashed_draft(f"draft stashed\n{BORDER}\n")


def test_the_fake_session_host_records_what_was_typed_for_each_task() -> None:
    host = FakeSessionHost()
    host.open(1)
    host.open(2)

    host.type_prompt(1, "first", STASH)
    host.type_prompt(2, "other")
    host.type_prompt(1, "/clear")

    assert host.typed_prompts == {
        1: [TypedPrompt("first", STASH), TypedPrompt("/clear", ())],
        2: [TypedPrompt("other", ())],
    }


def test_the_fake_session_host_types_into_no_session_that_is_not_live() -> None:
    host = FakeSessionHost()

    with pytest.raises(SessionHostError, match="no longer live"):
        host.type_prompt(1, "say ok")
    host.open(1)
    host.end(1)
    with pytest.raises(SessionHostError, match="no longer live"):
        host.type_prompt(1, "say ok")

    assert host.typed_prompts == {}
