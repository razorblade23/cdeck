from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from cdeck.board import web_push
from cdeck.changes import publishes_itself
from cdeck.routers.agent_rules import user_only
from cdeck.routers.deps import PushSenderDep, SessionDep

# Nothing here changes what a page shows of the board, so no change is published.
router = APIRouter(prefix="/web-push", tags=["web push"], dependencies=[Depends(publishes_itself)])


class PublicKeyRead(BaseModel):
    public_key: str  # VAPID, in URL-safe base64


class PushSubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=1)
    auth: str = Field(min_length=1)


class PushSubscriptionWrite(BaseModel):
    """A browser's push subscription, as its `toJSON()` gives it."""

    endpoint: str
    keys: PushSubscriptionKeys


# A push address travels in a request's body only: addresses of requests are logged.
class PushAddress(BaseModel):
    endpoint: str


@router.get("/public-key", response_model=PublicKeyRead)
def read_public_key(session: SessionDep):
    """The key a browser subscribes with. It is made when first asked for."""
    return PublicKeyRead(public_key=web_push.public_key(session))


@router.put("/subscriptions", status_code=204, dependencies=[user_only("change notifications")])
def register_subscription(body: PushSubscriptionWrite, session: SessionDep) -> None:
    """Enable a browser for Notifications. Safe to repeat."""
    web_push.register(session, body.endpoint, body.keys.p256dh, body.keys.auth)


@router.delete("/subscriptions", status_code=204, dependencies=[user_only("change notifications")])
def remove_subscription(body: PushAddress, session: SessionDep) -> None:
    web_push.remove(session, body.endpoint)


@router.post("/test", status_code=204, dependencies=[user_only("change notifications")])
def send_test_notification(body: PushAddress, session: SessionDep, sender: PushSenderDep) -> None:
    web_push.send_test(session, sender, body.endpoint)
