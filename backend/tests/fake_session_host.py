import asyncio
import os
from collections import deque
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import chain, count
from threading import Lock

from cdeck.session_host import (
    ASKS_FIRST,
    SHARED_SESSION_MESSAGE,
    Conversation,
    Exchange,
    LiveSession,
    ReportedState,
    SessionHostError,
    SessionState,
    Turn,
    Usage,
)


@dataclass(frozen=True)
class Launch:
    task_id: int
    working_dir: str
    conversation: Conversation
    model: str | None = None  # the `model` it was launched with
    agent: str | None = None  # the `agent` key it was launched with


@dataclass(frozen=True)
class TypedPrompt:
    text: str
    stash_keys: tuple[str, ...]


@dataclass(frozen=True)
class KeptImage:
    task_id: int
    path: str
    content: bytes


@dataclass
class KeptFile:
    task_id: int | None  # the Session it was pasted into; None for one only saved
    owner: str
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
        self._models: dict[int, str] = {}  # each live Session's model, unless it has none
        self._usage: dict[int, Usage] = {}
        # Whether each live Session's main turn is over, unless it has not said.
        self._main_turn_over: dict[int, tuple[bool, datetime]] = {}
        self._turns: dict[int, list[Turn]] = {}  # the log of each live Session
        # The conversation each live Session is in, reported or not.
        self._current: dict[int, str] = {}
        self._conversation_numbers = count(1)
        self._shared: set[int] = set()
        self._keys: dict[int, str] = {}  # each live Session's key, which a new one never shares
        self._key_numbers = count(1)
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
        self.files: list[KeptFile] = []  # the files of Tasks, until they are removed
        self.sweeps = 0  # how often those no longer wanted have been removed
        # The path of each image of a Session that is still live.
        self._live_images: dict[int, set[str]] = {}
        # Held while images are pasted or removed and while a Session's are let go, as the app
        # removes them in a thread of its own.
        self._images_lock = Lock()
        # What `type_prompt` has typed into each Task's Sessions, in order.
        self.typed_prompts: dict[int, list[TypedPrompt]] = {}
        # Set to make every paste of an image or a file fail with this message.
        self.paste_failure: str | None = None
        self.save_failure: str | None = None  # of `save_file`
        self.typing_failure: str | None = None  # of `type_prompt`
        self.turns_failure: Exception | None = None  # what `turns` raises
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
        self.during_save: Callable[[], object] | None = None  # a file is being saved
        self.during_typing: Callable[[], object] | None = None  # a prompt is being typed
        # Called every time, with the Task and the text, once `type_prompt` has typed it: what the
        # Agent does about it.
        self.when_typed: Callable[[int, str], object] | None = None
        # Called once, as an exchange is about to be discarded.
        self.during_discard: Callable[[], object] | None = None

    def launch(
        self,
        task_id: int,
        working_dir: str,
        conversation: Conversation,
        on_open: Callable[[], object] = lambda: None,
        model: str | None = None,
        agent: str | None = None,
    ) -> None:
        self.open(task_id)
        if model is not None:
            self._models[task_id] = model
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
        self.launches.append(Launch(task_id, working_dir, conversation, model, agent))
        if after_launch is not None:
            after_launch()

    def open(self, task_id: int, started_at: datetime | None = None) -> None:
        """Have a live Session for the Task, as one launched earlier would be."""
        self._close(task_id)  # a Task has one at a time
        self._live[task_id] = started_at or datetime.now(UTC)
        self._reported.pop(task_id, None)  # a new Session has reported nothing
        self._conversations.pop(task_id, None)
        self._models.pop(task_id, None)
        self._usage.pop(task_id, None)
        self._main_turn_over.pop(task_id, None)
        self._turns[task_id] = []
        self._current[task_id] = f"conversation-{next(self._conversation_numbers)}"
        self._shared.discard(task_id)
        self._keys[task_id] = f"key-{next(self._key_numbers)}"

    def share(self, task_id: int) -> None:
        """Have the tmux session of the Task's live Session hold another Task's Agent too."""
        assert task_id in self._live
        self._shared.add(task_id)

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

    def report_main_turn(self, task_id: int, over: bool) -> None:
        """Have the Task's live Session report whether its main agent's turn is over."""
        assert task_id in self._live
        if self._main_turn_over.get(task_id, (None,))[0] is not over:
            self._main_turn_over[task_id] = (over, datetime.now(UTC))

    def save_prompt(self, task_id: int, prompt: str) -> None:
        """Have the Task's live Session log the prompt sent in it, but report nothing yet, as a
        hook does that is still at work.
        """
        assert task_id in self._live
        turn = Turn(prompt, datetime.now(UTC), self._current[task_id])
        self._turns[task_id].append(turn)

    def forget_turns(self, task_id: int) -> None:
        """Have the log of the Task's live Session begin anew, as one that was damaged does."""
        self._turns[task_id] = []

    def begin_turn(self, task_id: int, prompt: str) -> None:
        """Have a prompt be sent in the Task's live Session, and its turn be under way."""
        self.save_prompt(task_id, prompt)
        self._conversations[task_id] = self._current[task_id]
        self.report(task_id, "working")
        self.report_main_turn(task_id, False)

    def end_turn(self, task_id: int, reply: str | None, state: SessionState = "ready") -> None:
        """Have the turn of the prompt sent last end, with this reply or without one, leaving the
        Session in this state.
        """
        if reply is not None:
            turns = self._turns[task_id]
            turns[-1] = replace(turns[-1], reply=reply, finished_at=datetime.now(UTC))
            self.finish_turn(task_id, reply, turns[-1].prompt)
        self.report(task_id, state)
        self.report_main_turn(task_id, True)

    def report_conversation(self, task_id: int, conversation_id: str | None) -> None:
        """Have the Task's live Session report the conversation it is in, once a prompt has been
        sent in it; None as after a switch to one with no prompt yet.
        """
        assert task_id in self._live
        if conversation_id is None:
            self._conversations.pop(task_id, None)
            self._current[task_id] = f"conversation-{next(self._conversation_numbers)}"
        else:
            self._conversations[task_id] = self._current[task_id] = conversation_id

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
            self._keys.pop(task_id, None)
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
        main_turns = {id: self._main_turn_over.get(id, (None, None)) for id in self._live}
        return [
            LiveSession(
                task_id,
                started,
                self._reported.get(task_id),
                self._conversations.get(task_id),
                self._usage.get(task_id),
                task_id in self._shared,
                model=self._models.get(task_id),
                key=self._keys.get(task_id),
                main_turn_over=main_turns[task_id][0],
                main_turn_since=main_turns[task_id][1],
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

    def turns(self, key: str) -> list[Turn]:
        if self.turns_failure is not None:
            raise self.turns_failure
        [task_id] = [task_id for task_id, own in self._keys.items() if own == key]
        return list(self._turns[task_id])

    def discard_exchange(self, exchange: Exchange) -> None:
        hook, self.during_discard = self.during_discard, None
        if hook is not None:
            hook()
        if exchange.task_id in self.undiscardable:
            raise SessionHostError("Could not remove the exchange.")
        self._ended_exchanges.pop(exchange.id, None)

    def attach(self, task_id: int, columns: int, rows: int) -> FakeAttachment:
        if self.attach_failure is not None:
            raise SessionHostError(self.attach_failure)
        if task_id in self._shared:
            raise SessionHostError(SHARED_SESSION_MESSAGE)
        attachment = FakeAttachment(task_id, columns, rows)
        if task_id not in self._live:
            attachment.exit()  # as `tmux attach` to a session that isn't there
        self.attachments.append(attachment)
        return attachment

    def type_prompt(self, task_id: int, text: str, stash_keys: tuple[str, ...] = ()) -> None:
        hook, self.during_typing = self.during_typing, None
        if hook is not None:
            hook()
        with self._images_lock:
            if task_id not in self._live:
                raise SessionHostError("The Session is no longer live.")
            if self.typing_failure is not None:
                raise SessionHostError(self.typing_failure)
            reported = self._reported.get(task_id)
            if reported is not None and reported.state == "needs_input":
                raise SessionHostError(f"{ASKS_FIRST}, so cdeck typed nothing.")
            self.typed_prompts.setdefault(task_id, []).append(TypedPrompt(text, stash_keys))
        if self.when_typed is not None:
            self.when_typed(task_id, text)

    def paste_image(self, task_id: int, name: str, content: bytes) -> None:
        if self.paste_failure is not None:
            raise SessionHostError(self.paste_failure)
        with self._images_lock:
            if task_id not in self._live:
                raise SessionHostError("The Session is no longer live.")
            path = f"/fake/images/{next(self._image_numbers)}/{name}"
            self.images.append(KeptImage(task_id, path, content))
            self._live_images.setdefault(task_id, set()).add(path)
            self.pastes.append((task_id, path))

    def paste_file(self, task_id: int, owner: str, name: str, content: bytes) -> None:
        if self.paste_failure is not None:
            raise SessionHostError(self.paste_failure)
        with self._images_lock:
            if task_id not in self._live:
                raise SessionHostError("The Session is no longer live.")
            path = f"/fake/files/{owner}/{name}"
            self.files.append(KeptFile(task_id, owner, path, content))
            self.pastes.append((task_id, path))

    def save_file(self, owner: str, name: str, content: bytes) -> str:
        hook, self.during_save = self.during_save, None
        if hook is not None:
            hook()
        if self.save_failure is not None:
            raise SessionHostError(self.save_failure)
        with self._images_lock:
            path = self._free_path(f"/fake/files/{owner}", name)
            self.files.append(KeptFile(None, owner, path, content))
            return path

    def _free_path(self, directory: str, name: str) -> str:
        """Numbered as `SavedFiles.save` does if the name is taken."""
        stem, extension = os.path.splitext(name)
        taken = {file.path for file in self.files}
        names = chain([name], (f"{stem}-{number}{extension}" for number in count(2)))
        return next(path for n in names if (path := f"{directory}/{n}") not in taken)

    def discard_file(self, path: str) -> None:
        self.files = [file for file in self.files if file.path != path]

    def files_directory(self, owner: str) -> str | None:
        kept = any(file.owner == owner for file in self.files)
        return f"/fake/files/{owner}" if kept else None

    def remove_task_files(
        self, scope: str, kept: Callable[[Collection[int]], Collection[str]]
    ) -> None:
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        listed = [f for f in self.files if f.owner.startswith(scope)]
        if listed:
            keep = set(kept(set(self._live)))
            self.files = [f for f in self.files if f not in listed or f.owner in keep]
        self.sweeps += 1

    def remove_ended_images(self) -> None:
        if self.listing_failure is not None:
            raise SessionHostError(self.listing_failure)
        with self._images_lock:
            live = set().union(*self._live_images.values())
            self.images = [image for image in self.images if image.path in live]

    def attach_command(self, task_id: int) -> str | None:
        return None if task_id in self._shared else f"fake attach task-{task_id}"
