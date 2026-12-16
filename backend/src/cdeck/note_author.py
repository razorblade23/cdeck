"""Who wrote a Note, in words: an Agent, cdeck or you. A leaf module, so the server and the
`cdeck task` command, which share no other code, can both use it.
"""


def words(author: str | None, *, you: str = "you") -> str:
    """ "an Agent" or "cdeck" for those authors; for anyone else, `you` as the caller words it."""
    return {"agent": "an Agent", "cdeck": "cdeck"}.get(author or "", you)
