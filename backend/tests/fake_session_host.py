from dataclasses import dataclass
from datetime import UTC, datetime

from cdeck.session_host import LiveSession, SessionHostError


@dataclass(frozen=True)
class Launch:
    task_id: int
    working_dir: str
    prompt: str


class FakeSessionHost:
    """An in-memory Session host. A test Starts over HTTP, then looks at what was launched."""

    def __init__(self) -> None:
        self.launches: list[Launch] = []
        self._live: dict[int, datetime] = {}
        # Set to make every launch fail with this message.
        self.launch_failure: str | None = None
        # Set to make listing the live Sessions fail with this message.
        self.listing_failure: str | None = None
        # Set to make every stop fail with this message.
        self.stop_failure: str | None = None

    def launch(self, task_id: int, working_dir: str, prompt: str) -> None:
        if self.launch_failure is not None:
            raise SessionHostError(self.launch_failure)
        self.launches.append(Launch(task_id, working_dir, prompt))
        self.open(task_id)

    def open(self, task_id: int, started_at: datetime | None = None) -> None:
        """Have a live Session for the Task, as one launched earlier would be."""
        self._live[task_id] = started_at or datetime.now(UTC)

    def started_at(self, task_id: int) -> datetime:
        """When the Task's live Session started."""
        return self._live[task_id]

    def end(self, task_id: int) -> None:
        """End the Task's Session, as Claude Code exiting would."""
        del self._live[task_id]

    def live_sessions(self) -> list[LiveSession]:
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        return [LiveSession(task_id, started) for task_id, started in self._live.items()]

    def stop(self, task_id: int) -> None:
        if self.stop_failure is not None:
            raise SessionHostError(self.stop_failure)
        self._live.pop(task_id, None)

    def attach_command(self, task_id: int) -> str:
        return f"fake attach task-{task_id}"
