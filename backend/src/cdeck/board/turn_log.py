"""What Continue fresh (ADR-0072) reads out of the log of a Session's turns: what came in after the
handoff prompt, in the conversation it was sent in and in the one that took its place.

`asked` is the turn of the handoff prompt, and `is_report` tells whether the Agent sent a prompt by
itself, as background work had something to tell.
"""

from collections.abc import Callable, Sequence

from cdeck.board.continuation_note import PassedOn
from cdeck.session_host import Turn

IsReport = Callable[[str], bool]


def after(asked: Turn, turns: Sequence[Turn]) -> list[Turn] | None:
    """The turns after `asked`; None if the log doesn't hold that one, so that any of them may be
    missing.
    """
    if not any(is_same_turn(turn, asked) for turn in turns):
        return None
    return [turn for turn in turns if turn.sent_at > asked.sent_at]


def since_clear(asked: Turn, turns: Sequence[Turn]) -> list[Turn]:
    """The turns of the conversation that took the place of the one `asked` was sent in."""
    return [
        turn
        for turn in turns
        if turn.sent_at > asked.sent_at and turn.conversation_id != asked.conversation_id
    ]


def has_own_prompt(turns: Sequence[Turn], is_report: IsReport) -> bool:
    """Whether any of the turns was begun by something else than background work."""
    return not all(is_report(turn.prompt) for turn in turns)


def passed_on(
    asked: Turn, written: Turn | None, turns: Sequence[Turn], is_report: IsReport
) -> list[PassedOn] | None:
    """What came in after `asked` in its conversation, with what the Agent answered; None if the
    log no longer goes back that far. `written` is the turn whose reply was the handoff.
    """
    later = after(asked, turns)
    if later is None:
        return None
    # A prompt queued behind the clear is logged as it is typed, and again as its turn begins in
    # the fresh conversation, which so has it already.
    repeated = {turn.prompt for turn in since_clear(asked, turns)}
    found: list[PassedOn] = []
    for turn in later:
        if turn.conversation_id != asked.conversation_id:
            continue
        # The handoff is no answer to what came in while it was written.
        answer = None if is_same_turn(turn, written) else turn.reply
        is_own = not is_report(turn.prompt)
        if not is_own or turn.prompt not in repeated:
            found.append(PassedOn(turn.prompt, answer, is_own))
        elif found and found[-1].answer is None:
            # It was typed during the turn of the one before, whose reply was then logged with it.
            found[-1] = found[-1]._replace(answer=answer)
    return found


def is_same_turn(turn: Turn, other: Turn | None) -> bool:
    """Whether they are one turn, which may have got its reply between two looks at it."""
    return other is not None and turn.sent_at == other.sent_at
