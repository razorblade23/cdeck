"""The conversation a Session reports, from the hooks it is launched with to what the Session host
lists: the one Resume is to continue.

As in `test_session_state`, a stand-in `claude` runs the hooks in a real tmux.
"""

from pathlib import Path
from typing import Any

import pytest
from test_session_host import Tmux, project_dir, tmux
from test_session_state import (
    Session,
    batch_ended,
    permission_asked,
    prompt_submitted,
    session,
    session_start,
    tool_ended,
    turn_ended,
)

__all__ = ["session", "tmux"]  # fixtures, shared with the Session host's other tests

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"


def of(conversation_id: str, event: dict[str, Any]) -> dict[str, Any]:
    """The event as Claude Code gives it in that conversation."""
    return {**event, "session_id": conversation_id}


def conversation(session: Session) -> str | None:
    return session.listed().conversation_id


def test_a_session_reports_the_conversation_a_prompt_was_sent_in(session: Session) -> None:
    session.report(of(FIRST, session_start()), of(FIRST, prompt_submitted()))

    assert conversation(session) == FIRST


def test_a_session_that_has_reported_nothing_has_no_conversation(session: Session) -> None:
    assert conversation(session) is None


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "fork", "something-new"])
def test_a_started_conversation_is_not_reported_until_a_prompt_is_sent_in_it(
    session: Session, source: str
) -> None:
    session.report(of(FIRST, prompt_submitted()))

    session.report(of(SECOND, session_start(source)))
    assert conversation(session) is None

    # Whatever else Claude Code says of it.
    session.report(
        of(SECOND, turn_ended()),
        of(SECOND, permission_asked()),
        of(SECOND, tool_ended()),
        of(SECOND, batch_ended()),
        of(SECOND, session_start("compact")),
    )
    assert conversation(session) is None

    session.report(of(SECOND, prompt_submitted()))
    assert conversation(session) == SECOND


@pytest.mark.parametrize("compacted", [FIRST, SECOND], ids=["same-id", "another-id"])
def test_compaction_leaves_the_conversation(session: Session, compacted: str) -> None:
    session.report(of(FIRST, session_start()), of(FIRST, prompt_submitted()))

    session.report(of(compacted, session_start("compact")))

    assert conversation(session) == FIRST


def test_a_prompt_alone_is_enough_to_report_its_conversation(session: Session) -> None:
    session.report(of(SECOND, prompt_submitted()))

    assert conversation(session) == SECOND


def test_the_conversation_is_found_again_by_a_new_host(tmux: Tmux, session: Session) -> None:
    session.report(of(FIRST, prompt_submitted()))

    assert [s.conversation_id for s in tmux.host().live_sessions()] == [FIRST]


def test_each_session_has_a_conversation_of_its_own(tmux: Tmux, tmp_path: Path) -> None:
    one = Session(tmux, project_dir(tmp_path, "one"), 1)
    twelve = Session(tmux, project_dir(tmp_path, "twelve"), 12)

    twelve.report(of(SECOND, prompt_submitted()))

    assert (conversation(one), conversation(twelve)) == (None, SECOND)
