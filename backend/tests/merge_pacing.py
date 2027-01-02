"""The time a waiting press of Merge goes by in tests (`merge_waiting.Pacing`): nothing sleeps."""

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta


class SkippingPacing:
    """Each pause returns at once and moves the clock on by the time between two looks.

    `between_looks` holds what happens between two looks: each pause calls the first of those left,
    after moving the clock, so a test sees `elapsed` as the next look will. With `held` set, a pause
    first waits until `held` is cleared, or it is woken or cdeck is to stop, as a real one does.
    """

    def __init__(self) -> None:
        self.began = datetime(2026, 1, 1, tzinfo=UTC)
        self.time = self.began
        self.between_looks: list[Callable[[], object]] = []
        self.held = False
        self.reached = threading.Event()  # set once a pause is held

    def now(self) -> datetime:
        return self.time

    @property
    def elapsed(self) -> timedelta:
        return self.time - self.began

    def pause(self, wake: threading.Event, stopping: threading.Event) -> None:
        while self.held:
            self.reached.set()
            if stopping.is_set() or wake.wait(0.01):
                return
        self.time += timedelta(seconds=15)
        assert self.elapsed <= timedelta(hours=2), "the wait never ended"
        if self.between_looks:
            self.between_looks.pop(0)()
