"""Whose act a request is: yours, or an Agent's (ADR-0036).

cdeck's pages send nothing and act as you; `cdeck task` always says it is an Agent's. This is a
record and no security boundary, as the API has no login.
"""

from enum import StrEnum
from typing import Annotated

from fastapi import Depends, Header


class Author(StrEnum):
    USER = "user"
    AGENT = "agent"


def _request_author(x_cdeck_author: Annotated[Author, Header()] = Author.USER) -> Author:
    return x_cdeck_author


# Takes the author of a write from the `X-Cdeck-Author` header.
RequestAuthor = Annotated[Author, Depends(_request_author)]
