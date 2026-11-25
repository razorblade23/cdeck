from collections.abc import Callable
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
        # Set to make every launch fail with this message, and `launch_output` to have it be
        # an early exit that printed that.
        self.launch_failure: str | None = None
        self.launch_output: str | None = None
        # Set to make listing the live Sessions fail with this message.
        self.listing_failure: str | None = None
        # Called once, during the next launch's watch for an early exit: the Session is live
        # but the launch has not yet returned.
        self.during_launch: Callable[[], object] | None = None
        # Called once, while the Sessions are next being listed.
        self.during_listing: Callable[[], object] | None = None

    def launch(self, task_id: int, working_dir: str, prompt: str) -> None:
        self.open(task_id)
        hook, self.during_launch = self.during_launch, None
        if hook is not None:
            hook()
        if self.launch_failure is not None:
            self.stop(task_id)
            raise SessionHostError(self.launch_failure, output=self.launch_output)
        self.launches.append(Launch(task_id, working_dir, prompt))

    def stop(self, task_id: int) -> None:
        self._live.pop(task_id, None)

    def open(self, task_id: int) -> None:
        """Have a live Session for the Task, as one launched earlier would be."""
        self._live[task_id] = datetime.now(UTC)

    def end(self, task_id: int) -> None:
        """End the Task's Session, as Claude Code exiting would."""
        del self._live[task_id]

    def live_sessions(self) -> list[LiveSession]:
        hook, self.during_listing = self.during_listing, None
        if hook is not None:
            hook()
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        return [LiveSession(task_id, started) for task_id, started in self._live.items()]

    def attach_command(self, task_id: int) -> str:
        return f"fake attach task-{task_id}"
