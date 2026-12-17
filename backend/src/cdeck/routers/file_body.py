"""A request whose body is one uploaded file, as it is."""

from typing import Any

from starlette.requests import Request

from cdeck.board import uploaded_files

# For a route's `openapi_extra`, as FastAPI can't tell what such a route reads.
FILE_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


async def read_file(request: Request) -> bytes:
    """The request's body, refusing one larger than a file may be. Raises ClientDisconnect if the
    browser gave up on the upload.
    """
    content = bytearray()
    size = 0
    # Taken to its end even when too large, as a browser still sending may miss the answer.
    async for chunk in request.stream():
        size += len(chunk)
        if size <= uploaded_files.MAX_FILE_BYTES:
            content += chunk
    uploaded_files.ensure_size(size)
    return bytes(content)
