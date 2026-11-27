from cdeck.push_sender import PushError, PushTarget, SubscriptionGone


class FakePushSender:
    """Push services that only note what they are sent. A test says what they answer."""

    def __init__(self) -> None:
        # Every message accepted, with the browser it was for, in order.
        self.sent: list[tuple[PushTarget, bytes]] = []
        # The push addresses whose subscriptions the services say are gone.
        self.gone: set[str] = set()
        # Set to make every other send fail with this message.
        self.failure: str | None = None

    def send(self, target: PushTarget, private_key: str, payload: bytes) -> None:
        if target.endpoint in self.gone:
            raise SubscriptionGone("The subscription is gone.")
        if self.failure is not None:
            raise PushError(self.failure)
        self.sent.append((target, payload))
