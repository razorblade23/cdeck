"""One value among the AppSettings, read and saved by its key."""

from sqlmodel import Session

from cdeck.board.models import AppSetting
from cdeck.db import lock_out_other_changes


def stored(session: Session, key: str) -> str | None:
    setting = session.get(AppSetting, key)
    return None if setting is None else setting.value


def save(session: Session, key: str, value: str) -> None:
    """Save the value and commit."""
    lock_out_other_changes(session)  # two first settings must not both insert the row
    setting = session.get(AppSetting, key)
    if setting is None:
        session.add(AppSetting(key=key, value=value))
    else:
        setting.value = value
        session.add(setting)
    session.commit()
