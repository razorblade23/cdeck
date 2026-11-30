import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import count
from threading import Event, Lock

from cdeck.session_host import (
    Conversation,
    Exchange,
    LiveSession,
    ReportedState,
    SessionHostError,
    SessionState,
    Skill,
    Usage,
)


@dataclass(frozen=True)
class Launch:
    task_id: int
    working_dir: str
    conversation: Conversation


@dataclass(frozen=True)
class KeptImage:
    task_id: int
    path: str
    content: bytes


class FakeAttachment:
    """A viewer of a fake Session. A test says what it shows, then looks at what it was sent.

    The app runs it in a thread of its own, so a test only ever adds to or reads these lists.
    """

    def __init__(self, task_id: int, columns: int, rows: int) -> None:
        self.task_id = task_id
        self.sizes = [(columns, rows)]  # the initial size, then each resize
        self.written = bytearray()
        self.closed = False
        self.client_exited = False
        self._output: deque[bytes] = deque()

    def show(self, output: bytes) -> None:
        """Have the viewer's client print this."""
        self._output.append(output)

    def exit(self) -> None:
        """Have the viewer's client exit, once what it printed has been read."""
        self.client_exited = True

    async def read(self) -> bytes:
        while not self.closed:
            if self._output:
                return self._output.popleft()
            if self.client_exited:
                break
            await asyncio.sleep(0.005)
        return b""

    async def write(self, data: bytes) -> None:
        if not self.closed:
            self.written += data

    def resize(self, columns: int, rows: int) -> None:
        if not self.closed:
            self.sizes.append((columns, rows))

    async def close(self) -> None:
        self.closed = True


def _no_model(exchange: Exchange) -> str:
    raise SessionHostError("There is no model to condense with.")


class FakeSessionHost:
    """An in-memory Session host. A test Starts or Resumes over HTTP, then looks at what was
    launched.
    """

    def __init__(self) -> None:
        self.launches: list[Launch] = []
        # The Tasks with a live Session as each launch opened its own.
        self.live_at_launches: list[list[int]] = []
        self._live: dict[int, datetime] = {}
        self._reported: dict[int, ReportedState] = {}
        self._conversations: dict[int, str] = {}
        self._usage: dict[int, Usage] = {}
        # The exchange of each live Session's last finished turn, by Task id, and those of ended
        # Sessions that have not been discarded.
        self._exchanges: dict[int, Exchange] = {}
        self._ended_exchanges: dict[str, Exchange] = {}
        self._exchange_ids = count(1)
        self.pickups = 0  # how often the exchanges of ended Sessions have been asked for
        # Set to have no ended exchange be handed out, as to an app that is down.
        self.exchanges_withheld = False
        # The Tasks whose exchanges cannot be discarded.
        self.undiscardable: set[int] = set()
        self.attachments: list[FakeAttachment] = []
        # The images kept, those of ended Sessions until they are removed, and what was pasted
        # into which Task's Session, in order.
        self.images: list[KeptImage] = []
        self.pastes: list[tuple[int, str]] = []
        self._image_numbers = count(1)
        # The path of each image of a Session that is still live.
        self._live_images: dict[int, set[str]] = {}
        # Held while images are pasted or removed and while a Session's are let go, as the app
        # removes them in a thread of its own.
        self._images_lock = Lock()
        # Set to make every paste of an image fail with this message.
        self.image_paste_failure: str | None = None
        # The skills listed regardless of Project, and those listed besides them in each working
        # directory, which a test sets.
        self.global_skills: list[Skill] = []
        self.project_skills: dict[str, list[Skill]] = {}
        # Why listing the skills fails, by the working directory; None for the global listing.
        self.skill_listing_failures: dict[str | None, str] = {}
        # The working directory of each listing asked for; None for a global one.
        self.skill_listings: list[str | None] = []
        # What the latest listing of skills was given to be cut short with.
        self.skill_listing_stop: Event | None = None
        # Called once, during the next listing of skills.
        self.during_skill_listing: Callable[[], object] | None = None
        # Set to make every attach fail with this message.
        self.attach_failure: str | None = None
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
        # Called once, as an exchange is about to be discarded.
        self.during_discard: Callable[[], object] | None = None
        # What condensing an exchange does: it returns the note, or raises as a call that fails
        # does. A test has it wait to keep a call in progress. Unless a test says otherwise,
        # every call fails.
        self.condensing: Callable[[Exchange], str] = _no_model
        # Each exchange asked to be condensed, and the model asked for.
        self.condense_calls: list[tuple[Exchange, str]] = []
        # What the latest call was given to be cut short with.
        self.condense_stop: Event | None = None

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
            self._close(task_id)
            raise SessionHostError(self.launch_failure, output=self.launch_output)
        if task_id not in self._live:
            raise SessionHostError("The Session was stopped while Claude Code was starting.")
        self.launches.append(Launch(task_id, working_dir, conversation))
        if after_launch is not None:
            after_launch()

    def open(self, task_id: int, started_at: datetime | None = None) -> None:
        """Have a live Session for the Task, as one launched earlier would be."""
        self._close(task_id)  # a Task has one at a time
        self._live[task_id] = started_at or datetime.now(UTC)
        self._reported.pop(task_id, None)  # a new Session has reported nothing
        self._conversations.pop(task_id, None)
        self._usage.pop(task_id, None)

    def report_usage(self, task_id: int, usage: Usage) -> None:
        """Have the Task's live Session hold this report of context use and plan limits."""
        assert task_id in self._live
        self._usage[task_id] = usage

    def report(self, task_id: int, state: SessionState, since: datetime | None = None) -> None:
        """Have the Task's live Session report its state. As with a real one, the time it began
        stays while the state does, unless the test says when it began.
        """
        assert task_id in self._live
        last = self._reported.get(task_id)
        if since is None and last is not None and last.state == state:
            return
        self._reported[task_id] = ReportedState(state, since or datetime.now(UTC))

    def report_conversation(self, task_id: int, conversation_id: str | None) -> None:
        """Have the Task's live Session report the conversation it is in, once a prompt has been
        sent in it; None as after a switch to one with no prompt yet.
        """
        assert task_id in self._live
        if conversation_id is None:
            self._conversations.pop(task_id, None)
        else:
            self._conversations[task_id] = conversation_id

    def started_at(self, task_id: int) -> datetime:
        """When the Task's live Session started."""
        return self._live[task_id]

    def finish_turn(
        self, task_id: int, reply: str, prompt: str = "go on", finished_at: datetime | None = None
    ) -> None:
        """Have the main agent finish a turn in the Task's live Session, whose exchange takes the
        place of the one before.
        """
        self._exchanges[task_id] = Exchange(
            task_id=task_id,
            prompt=prompt,
            reply=reply,
            finished_at=finished_at or datetime.now(UTC),
            session_launched_at=self._live[task_id],
            id=str(next(self._exchange_ids)),
        )

    def leave_exchange(self, task_id: int, reply: str, finished_at: datetime | None = None) -> None:
        """Leave the exchange of a Session of the Task that has come and gone without ever being
        listed as live.
        """
        now = datetime.now(UTC)
        exchange_id = str(next(self._exchange_ids))
        exchange = Exchange(task_id, "go on", reply, finished_at or now, now, exchange_id)
        self._ended_exchanges[exchange_id] = exchange

    def end(self, task_id: int) -> None:
        """End the Task's Session, as Claude Code exiting would."""
        assert task_id in self._live
        self._close(task_id)

    def _close(self, task_id: int) -> None:
        """End the Task's Session, if it has one, leaving its exchange to be picked up."""
        with self._images_lock:  # no paste between the two
            self._live.pop(task_id, None)
            self._live_images.pop(task_id, None)
        exchange = self._exchanges.pop(task_id, None)
        if exchange is not None:
            self._ended_exchanges[exchange.id] = exchange
        self._end_viewers(task_id)

    def _end_viewers(self, task_id: int) -> None:
        for attachment in self.attachments:
            if attachment.task_id == task_id:
                attachment.exit()

    def live_sessions(self) -> list[LiveSession]:
        hook, self.during_listing = self.during_listing, None
        if hook is not None:
            hook()
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        return [
            LiveSession(
                task_id,
                started,
                self._reported.get(task_id),
                self._conversations.get(task_id),
                self._usage.get(task_id),
            )
            for task_id, started in self._live.items()
        ]

    def stop(self, task_id: int) -> None:
        hook, self.during_stop = self.during_stop, None
        if hook is not None:
            hook()
        if self.stop_failure is not None:
            raise SessionHostError(self.stop_failure)
        self._close(task_id)

    def ended_exchanges(self) -> list[Exchange]:
        self.pickups += 1
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        if self.exchanges_withheld:
            return []
        return list(self._ended_exchanges.values())

    def discard_exchange(self, exchange: Exchange) -> None:
        hook, self.during_discard = self.during_discard, None
        if hook is not None:
            hook()
        if exchange.task_id in self.undiscardable:
            raise SessionHostError("Could not remove the exchange.")
        self._ended_exchanges.pop(exchange.id, None)

    def condense(self, exchange: Exchange, model: str, stop: Event | None = None) -> str:
        self.condense_stop = stop
        self.condense_calls.append((exchange, model))
        return self.condensing(exchange)

    def list_skills(self, working_dir: str | None, stop: Event | None = None) -> list[Skill]:
        self.skill_listing_stop = stop
        self.skill_listings.append(working_dir)
        hook, self.during_skill_listing = self.during_skill_listing, None
        if hook is not None:
            hook()
        if working_dir in self.skill_listing_failures:
            raise SessionHostError(self.skill_listing_failures[working_dir])
        if working_dir is None:
            return list(self.global_skills)
        # As Claude Code does, a directory's listing holds the global skills too.
        listed = {s.name: s for s in self.global_skills}
        listed.update({s.name: s for s in self.project_skills.get(working_dir, [])})
        return list(listed.values())

    def attach(self, task_id: int, columns: int, rows: int) -> FakeAttachment:
        if self.attach_failure is not None:
            raise SessionHostError(self.attach_failure)
        attachment = FakeAttachment(task_id, columns, rows)
        if task_id not in self._live:
            attachment.exit()  # as `tmux attach` to a session that isn't there
        self.attachments.append(attachment)
        return attachment

    def paste_image(self, task_id: int, name: str, content: bytes) -> None:
        if self.image_paste_failure is not None:
            raise SessionHostError(self.image_paste_failure)
        with self._images_lock:
            if task_id not in self._live:
                raise SessionHostError("The Session is no longer live.")
            path = f"/fake/images/{next(self._image_numbers)}/{name}"
            self.images.append(KeptImage(task_id, path, content))
            self._live_images.setdefault(task_id, set()).add(path)
            self.pastes.append((task_id, path))

    def remove_ended_images(self) -> None:
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        with self._images_lock:
            live = set().union(*self._live_images.values())
            self.images = [image for image in self.images if image.path in live]

    def attach_command(self, task_id: int) -> str:
        return f"fake attach task-{task_id}"
