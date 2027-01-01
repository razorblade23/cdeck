"""The offer of Continue fresh: whether a page shows it beside the Context figure, and from which
Context use on. One setting for all Projects and Agents.
"""

from dataclasses import dataclass

from sqlmodel import Session

from cdeck.board import app_settings
from cdeck.board.errors import InvalidInput

SHOWN_KEY = "continue_fresh_offer_shown"  # "true" or "false", among the AppSettings
PERCENTAGE_KEY = "continue_fresh_offer_percentage"

DEFAULT_PERCENTAGE = 70


@dataclass(frozen=True)
class Offer:
    shown: bool
    percentage: int  # of Context use, from 1 to 100


def get_offer(session: Session) -> Offer:
    """The setting as stored. What is unset, or can't be read, is the default: shown, at 70."""
    return Offer(
        shown=app_settings.stored(session, SHOWN_KEY) != "false",
        percentage=_percentage(app_settings.stored(session, PERCENTAGE_KEY)),
    )


def set_shown(session: Session, shown: bool) -> None:
    app_settings.save(session, SHOWN_KEY, "true" if shown else "false")


def set_percentage(session: Session, percentage: object) -> None:
    """Anything but a whole number from 1 to 100 is refused with InvalidInput
    `percentage_invalid`, and changes nothing.
    """
    if type(percentage) is not int or not 1 <= percentage <= 100:
        raise InvalidInput(
            "percentage_invalid", "The percentage must be a whole number from 1 to 100."
        )
    app_settings.save(session, PERCENTAGE_KEY, str(percentage))


def _percentage(value: str | None) -> int:
    try:
        percentage = int(value or "")
    except ValueError:
        return DEFAULT_PERCENTAGE
    return percentage if 1 <= percentage <= 100 else DEFAULT_PERCENTAGE
