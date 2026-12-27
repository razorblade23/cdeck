"""The offer of Continue fresh: whether a page shows it beside the Context figure, and from which
Context use on. One setting for all Projects and Agents.
"""

from dataclasses import dataclass

from sqlmodel import Session

from cdeck.board.errors import InvalidInput
from cdeck.board.models import AppSetting
from cdeck.db import lock_out_other_changes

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
        shown=_stored(session, SHOWN_KEY) != "false",
        percentage=_percentage(_stored(session, PERCENTAGE_KEY)),
    )


def set_shown(session: Session, shown: bool) -> None:
    _set(session, SHOWN_KEY, "true" if shown else "false")


def set_percentage(session: Session, percentage: object) -> None:
    """Anything but a whole number from 1 to 100 is refused with InvalidInput
    `percentage_invalid`, and changes nothing.
    """
    if type(percentage) is not int or not 1 <= percentage <= 100:
        raise InvalidInput(
            "percentage_invalid", "The percentage must be a whole number from 1 to 100."
        )
    _set(session, PERCENTAGE_KEY, str(percentage))


def _stored(session: Session, key: str) -> str | None:
    setting = session.get(AppSetting, key)
    return None if setting is None else setting.value


def _percentage(value: str | None) -> int:
    try:
        percentage = int(value or "")
    except ValueError:
        return DEFAULT_PERCENTAGE
    return percentage if 1 <= percentage <= 100 else DEFAULT_PERCENTAGE


def _set(session: Session, key: str, value: str) -> None:
    lock_out_other_changes(session)  # two first settings must not both insert the row
    setting = session.get(AppSetting, key)
    if setting is None:
        session.add(AppSetting(key=key, value=value))
    else:
        setting.value = value
        session.add(setting)
    session.commit()
