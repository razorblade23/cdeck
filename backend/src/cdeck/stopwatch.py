"""Where the time of one piece of work goes, part by part. Code on the way names a part with
`spending`, which counts for the stopwatch of its thread, and does nothing where there is none.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from time import monotonic

PLACE = "waiting for a place"
GITHUB = "GitHub"
GIT = "git"
DATABASE = "waiting for the database"
STEP = "starting the Run's step"

_here = threading.local()


class Stopwatch:
    """Counts from when it is made, at first as waiting for a place. One thread counts at a time."""

    def __init__(self) -> None:
        self._began = self._since = monotonic()
        self._part: str | None = PLACE
        self._seconds: dict[str | None, float] = dict.fromkeys(
            (PLACE, GITHUB, GIT, DATABASE, STEP, None), 0.0
        )

    def turn_to(self, part: str | None) -> str | None:
        """Count from now on for this part, or for none, and return the one counted until now."""
        now = monotonic()
        self._seconds[self._part] += now - self._since
        before, self._part, self._since = self._part, part, now
        return before

    def count(self, part: str, seconds: float) -> None:
        self._seconds[part] += seconds

    def unnamed(self) -> float:
        """The seconds so far that are in no part."""
        self.turn_to(self._part)
        return self._seconds[None]

    def total(self) -> float:
        return monotonic() - self._began

    @contextmanager
    def on_this_thread(self) -> Iterator[None]:
        """Have `spending` count for this stopwatch in this thread."""
        _here.stopwatch = self
        try:
            yield
        finally:
            del _here.stopwatch

    @contextmanager
    def spending(self, part: str) -> Iterator[None]:
        # What the start of a step waits for is all that start's.
        if self._part == STEP:
            yield
            return
        before = self.turn_to(part)
        try:
            yield
        finally:
            self.turn_to(before)

    def __str__(self) -> str:
        return ", ".join(f"{part} {s:.1f} s" for part, s in self._seconds.items() if part)


@contextmanager
def spending(part: str) -> Iterator[None]:
    """Count the time of the block for this part, and not for the part around it."""
    found: Stopwatch | None = getattr(_here, "stopwatch", None)
    if found is None:
        yield
        return
    with found.spending(part):
        yield
