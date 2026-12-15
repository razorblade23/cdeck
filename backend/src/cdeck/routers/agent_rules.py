"""What an Agent may not do through the API (ADR-0036), in one place.

An Agent is whoever sends `X-Cdeck-Author: agent`, which is all of `cdeck task`. Every route that
writes either refuses it, with `user_only`, or says it may, with `agent_may`; a test fails for
a writing route that does neither, so that a new route is not left open by forgetting.
"""

from collections.abc import Callable
from typing import Any

from fastapi import params
from fastapi.params import Depends

from cdeck.board.authors import Author, RequestAuthor
from cdeck.board.errors import Forbidden

RULE_ATTRIBUTE = "agent_rule"


def refuse_agent(author: Author, what: str) -> None:
    """For a route that refuses an Agent only in part. `what` completes "An Agent may not ..."."""
    if author is Author.AGENT:
        raise Forbidden("agent_forbidden", f"An Agent may not {what}; only you can.")


def user_only(what: str) -> params.Depends:
    """For a route's `dependencies`: refuses an Agent, saying it may not do `what`."""

    def check(author: RequestAuthor) -> None:
        refuse_agent(author, what)

    return _marked(check, "user_only")


def agent_may(why: str) -> params.Depends:
    """For a route's `dependencies`: an Agent may call it. `why` says so for whoever reads the
    route; a rule of its own may still refuse part of it, with `refuse_agent`.
    """
    del why

    def allow() -> None:
        return None

    return _marked(allow, "agent_may")


def _marked(check: Callable[..., Any], rule: str) -> Depends:
    setattr(check, RULE_ATTRIBUTE, rule)
    return Depends(check)
