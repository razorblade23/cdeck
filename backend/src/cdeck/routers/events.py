"""The event stream: server-sent events that tell an open page that something changed."""

from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent

router = APIRouter(tags=["events"])


@router.get("/events", response_class=EventSourceResponse)
async def stream_events(request: Request) -> AsyncIterator[ServerSentEvent]:
    """A message, carrying no data, whenever something changed. While there is nothing to say,
    FastAPI sends a comment now and then, which keeps the connection alive.
    """
    async for changed in request.app.state.changes.listen():
        if changed:
            # An empty `data` line: a browser passes on no event that lacks one.
            yield ServerSentEvent(raw_data="")
        else:
            # Sent at once: a proxy may hold back even the answer's headers until there is
            # something to pass on, and the browser would not know it has connected.
            yield ServerSentEvent(comment="listening")
