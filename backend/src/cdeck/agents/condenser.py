"""The Agent interface for condensing an exchange into a Handoff note."""

from threading import Event
from typing import Protocol

from cdeck.exchange_files import Exchange


class Condenser(Protocol):
    def condense(self, exchange: Exchange, model: str, stop: Event | None = None) -> str:
        """Condense the exchange, with the model of this name, into the text of a Handoff note
        of at most two short lines: where the work stands, then the next step. This takes a
        while. Setting `stop` cuts it short, ending whatever it runs.

        Raises SessionHostError if no note comes of it, as CondensingUnfinished if that is
        because it was cut short, by `stop` or from outside.
        """
        ...
