"""The memory limit of each step of a Run: whether there is one, and how high (ADR-0083). One
setting for all Projects and Agents.
"""

from dataclasses import dataclass

from sqlmodel import Session

from cdeck.agents import step_scope
from cdeck.board import app_settings
from cdeck.board.errors import InvalidInput

LIMITED_KEY = "step_memory_limited"  # "true" or "false", among the AppSettings
GIGABYTES_KEY = "step_memory_gigabytes"

DEFAULT_GIGABYTES = step_scope.DEFAULT_LIMIT // step_scope.GIGABYTE
MOST_GIGABYTES = 1024


@dataclass(frozen=True)
class StepMemory:
    limited: bool
    gigabytes: int  # from 1 to MOST_GIGABYTES, kept while the limit is off


def get_setting(session: Session) -> StepMemory:
    """The setting as stored. What is unset, or can't be read, is the default: limited, at 8 GB."""
    return StepMemory(
        limited=app_settings.stored(session, LIMITED_KEY) != "false",
        gigabytes=_gigabytes(app_settings.stored(session, GIGABYTES_KEY)),
    )


def limit_bytes(session: Session) -> int | None:
    """The limit a step that starts now gets, in bytes; None while it is turned off."""
    setting = get_setting(session)
    return setting.gigabytes * step_scope.GIGABYTE if setting.limited else None


def set_limited(session: Session, limited: bool) -> None:
    app_settings.save(session, LIMITED_KEY, "true" if limited else "false")


def set_gigabytes(session: Session, gigabytes: object) -> None:
    """Anything but a whole number from 1 to 1024 is refused with InvalidInput
    `gigabytes_invalid`, and changes nothing.
    """
    if type(gigabytes) is not int or not 1 <= gigabytes <= MOST_GIGABYTES:
        raise InvalidInput(
            "gigabytes_invalid",
            f"The limit must be a whole number of GB from 1 to {MOST_GIGABYTES}.",
        )
    app_settings.save(session, GIGABYTES_KEY, str(gigabytes))


def _gigabytes(value: str | None) -> int:
    try:
        gigabytes = int(value or "")
    except ValueError:
        return DEFAULT_GIGABYTES
    return gigabytes if 1 <= gigabytes <= MOST_GIGABYTES else DEFAULT_GIGABYTES
