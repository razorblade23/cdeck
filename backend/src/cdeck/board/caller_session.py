"""Which Session a request comes from, when it comes from one (ADR-0036).

cdeck puts the Task's id in the environment of its Session (`CDECK_SESSION_TASK`), and
`cdeck task` sends it in `X-Cdeck-Session`. A Task has at most one live Session, so the id
names it. It is cdeck's own key, not the number `T-42` means: never show it as that. Like the
author, this is a record and no security boundary: the API has no login.
"""

from typing import Annotated

from fastapi import Depends, Header


def _request_session(x_cdeck_session: Annotated[int | None, Header()] = None) -> int | None:
    return x_cdeck_session


# The id of the Task whose Session sent the request; None for a request that comes from no Session,
# such as one from cdeck's pages.
CallerSession = Annotated[int | None, Depends(_request_session)]
