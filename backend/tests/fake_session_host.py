from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from cdeck.session_host import Conversation, LiveSession, SessionHostError


@dataclass(frozen=True)
class Launch:
    task_id: int
    working_dir: str
    conversation: Conversation


class FakeSessionHost:
    """An in-memory Session host. A test Starts or Resumes over HTTP, then looks at what was
    launched.
    """

    def __init__(self) -> None:
        self.launches: list[Launch] = []
        # The Tasks with a live Session as each launch opened its own.
        self.live_at_launches: list[list[int]] = []
        self._live: dict[int, datetime] = {}
        # Set to make every launch fail with this message, and `launch_output` to have it be
        # an early exit that printed that.
        self.launch_failure: str | None = None
        self.launch_output: str | None = None
        # Set to make listing the live Sessions fail with this message.
        self.listing_failure: str | None = None
        # Set to make every stop fail with this message.
        self.stop_failure: str | None = None
        # Each is called once. `during_open`: the next launch's Session is live, but its
        # `on_open` has not been called. `during_launch`: that has, and the watch for an early
        # exit is on. `after_launch`: the watch is over, but the launch has not yet returned.
        # `during_listing`: the Sessions are being listed. `during_stop`: a Session is being
        # stopped, and is still live.
        self.during_open: Callable[[], object] | None = None
        self.during_launch: Callable[[], object] | None = None
        self.after_launch: Callable[[], object] | None = None
        self.during_listing: Callable[[], object] | None = None
        self.during_stop: Callable[[], object] | None = None

    def launch(
        self,
        task_id: int,
        working_dir: str,
        conversation: Conversation,
        on_open: Callable[[], object] = lambda: None,
    ) -> None:
        self.open(task_id)
        self.live_at_launches.append(sorted(self._live))
        during_open, self.during_open = self.during_open, None
        during_launch, self.during_launch = self.during_launch, None
        after_launch, self.after_launch = self.after_launch, None
        if during_open is not None:
            during_open()
        on_open()
        if during_launch is not None:
            during_launch()
        if self.launch_failure is not None:
            self._live.pop(task_id, None)
            raise SessionHostError(self.launch_failure, output=self.launch_output)
        if task_id not in self._live:
            raise SessionHostError("The Session was stopped while Claude Code was starting.")
        self.launches.append(Launch(task_id, working_dir, conversation))
        if after_launch is not None:
            after_launch()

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
        hook, self.during_listing = self.during_listing, None
        if hook is not None:
            hook()
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        return [LiveSession(task_id, started) for task_id, started in self._live.items()]

    def stop(self, task_id: int) -> None:
        hook, self.during_stop = self.during_stop, None
        if hook is not None:
            hook()
        if self.stop_failure is not None:
            raise SessionHostError(self.stop_failure)
        self._live.pop(task_id, None)

    def attach_command(self, task_id: int) -> str:
        return f"fake attach task-{task_id}"
