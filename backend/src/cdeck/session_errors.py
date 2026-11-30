"""What the Session host and the Agent interfaces raise."""


class SessionHostError(Exception):
    """The Session host could not do what it was asked, such as launch, list or stop a Session.
    The message is meant for the user.
    """

    def __init__(self, message: str, output: str | None = None) -> None:
        super().__init__(message)
        self.output = output  # what Claude Code printed, if it exited as soon as it started


class CondensingUnfinished(SessionHostError):
    """The call to condense an exchange was cut short before it could succeed or fail, as when
    cdeck shuts down, so the exchange is still to be condensed.
    """
