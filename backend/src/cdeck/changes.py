"""Telling whoever listens, such as an open page's event stream, that something changed.

Only that much is said: a listener asks again for whatever it shows.
"""

import asyncio
import contextlib
import signal
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from types import FrameType

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class Changes:
    """The news of changes, for one run of the app. It must be made in the app's event loop, and
    is listened to there.
    """

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._listeners: set[asyncio.Event] = set()  # each set while its listener has news
        self._closed = False

    def publish(self) -> None:
        """Say that something changed. May be called from any thread."""
        self.call_in_loop(self._wake_listeners)

    def close(self) -> None:
        """End all listening, now and from now on. May be called from any thread, and from a
        signal handler.
        """
        self.call_in_loop(self._set_closed)

    async def listen(self) -> AsyncIterator[bool]:
        """Yield False at once, as the listening begins. Then yield True after something has
        changed, once for all that changed since the last time, until the news is closed.
        """
        news = asyncio.Event()
        self._listeners.add(news)
        try:
            yield False
            while not self._closed:
                await news.wait()
                news.clear()
                if not self._closed:
                    yield True
        finally:
            self._listeners.discard(news)

    def call_in_loop(self, function: Callable[[], None]) -> None:
        """Have the app's event loop call the function soon. May be called from any thread, and
        from a signal handler.
        """
        with contextlib.suppress(RuntimeError):  # the loop has closed: nobody is listening
            self._loop.call_soon_threadsafe(function)

    def _wake_listeners(self) -> None:
        for news in self._listeners:
            news.set()

    def _set_closed(self) -> None:
        self._closed = True
        self._wake_listeners()


@contextlib.contextmanager
def closed_on_shutdown(changes: Changes, stopping: threading.Event) -> Iterator[None]:
    """While the context lasts, close the news and set `stopping`, which cuts short what a
    request waits for, as soon as the process is told to stop. `stopping` is set as the context
    ends too.

    The server waits for every response to finish before it shuts the app down, so an event
    stream or a slow answer has to end before then, and the app is told of the shutdown too late.
    The signals are therefore watched for, and then handled as before. Only the main thread can do
    that, which is where a server runs the app.
    """
    replaced = {}
    watched = (signal.SIGINT, signal.SIGTERM)
    if threading.current_thread() is not threading.main_thread():
        watched = ()
    for number in watched:
        previous = signal.getsignal(number)
        if not callable(previous):  # nothing handles it, so the process just ends
            continue

        def handle(number: int, frame: FrameType | None, previous=previous) -> None:
            # Set from the loop, not here: a handler can interrupt another that is setting it,
            # and would then wait for ever for the event's lock, which does not nest.
            changes.call_in_loop(stopping.set)
            changes.close()
            previous(number, frame)

        replaced[number] = previous
        signal.signal(number, handle)
    try:
        yield
    finally:
        for number, previous in replaced.items():
            signal.signal(number, previous)
        stopping.set()  # only once no handler of ours can interrupt it


# The HTTP methods that change nothing.
READING_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def publishes_itself(request: Request) -> None:
    """A route's dependency, for requests that publish their changes themselves, if they make any,
    so that none is published for them.
    """
    request.state.publishes_itself = True


class PublishRequestedChanges:
    """Publishes a change once a request that may have made one has succeeded: any that does more
    than read, unless it publishes for itself. A refused request changes nothing in the database.
    """

    def __init__(self, app: ASGIApp, publish: Callable[[], object]) -> None:
        self.app = app
        self.publish = publish

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in READING_METHODS:
            await self.app(scope, receive, send)
            return

        async def publishing_send(message: Message) -> None:
            # As the answer begins, by when the change is saved. What the request leaves to be
            # done after it, such as a first Sync, publishes for itself.
            answers = message["type"] == "http.response.start" and message["status"] < 400
            if answers and not scope.get("state", {}).get("publishes_itself"):
                self.publish()
            await send(message)

        await self.app(scope, receive, publishing_send)
