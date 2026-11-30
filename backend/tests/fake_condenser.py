from collections.abc import Callable
from threading import Event

from cdeck.session_errors import SessionHostError
from cdeck.session_host import Exchange


def _no_model(exchange: Exchange) -> str:
    raise SessionHostError("There is no model to condense with.")


class FakeCondenser:
    """A condenser that asks no model: a test says what comes of a call."""

    def __init__(self) -> None:
        # What condensing an exchange does: it returns the note, or raises as a call that fails
        # does. A test has it wait to keep a call in progress. Unless a test says otherwise,
        # every call fails.
        self.condensing: Callable[[Exchange], str] = _no_model
        # Each exchange asked to be condensed, and the model asked for.
        self.condense_calls: list[tuple[Exchange, str]] = []
        # What the latest call was given to be cut short with.
        self.condense_stop: Event | None = None

    def condense(self, exchange: Exchange, model: str, stop: Event | None = None) -> str:
        self.condense_stop = stop
        self.condense_calls.append((exchange, model))
        return self.condensing(exchange)
