"""Notification dispatch. In-app is stored in PostgreSQL; email/SMS/WhatsApp/push go through pluggable channel
providers so no vendor is coupled to the core. Unconfigured channels record a 'skipped' delivery."""
import logging
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Notification, NotificationDelivery, User

log = logging.getLogger("ovelo.notifications")


class ChannelProvider(Protocol):
    name: str

    def send(self, user: User, title: str, body: str | None) -> str | None:  # returns provider reference
        ...


class _Unconfigured:
    def __init__(self, name: str):
        self.name = name

    def send(self, user: User, title: str, body: str | None) -> str | None:
        raise NotImplementedError(f"{self.name} provider not configured")


class _LogProvider:
    """Development provider: writes the message to the server log instead of sending it."""

    def __init__(self, name: str):
        self.name = name

    def send(self, user: User, title: str, body: str | None) -> str | None:
        log.info("[%s -> user %s] %s | %s", self.name, user.id, title, body)
        return None


def _provider(channel: str) -> ChannelProvider:
    configured = {"email": settings.EMAIL_PROVIDER, "sms": settings.SMS_PROVIDER, "whatsapp": settings.SMS_PROVIDER,
                  "push": settings.PUSH_PROVIDER}.get(channel, "none")
    if configured == "log":
        return _LogProvider(channel)
    return _Unconfigured(channel)


def notify(
    db: Session,
    user_id: int,
    category: str,
    title: str,
    body: str | None = None,
    link: str | None = None,
    channels: tuple[str, ...] = (),
    dedup_key: str | None = None,
) -> Notification | None:
    if dedup_key:
        existing = db.scalar(
            select(Notification).where(Notification.user_id == user_id, Notification.dedup_key == dedup_key)
        )
        if existing:
            return None
    n = Notification(user_id=user_id, category=category, title=title, body=body, link=link, dedup_key=dedup_key)
    db.add(n)
    db.flush()
    db.add(NotificationDelivery(notification_id=n.id, channel="in_app", status="sent"))
    user = db.get(User, user_id)
    for ch in channels:
        try:
            ref = _provider(ch).send(user, title, body)
            db.add(NotificationDelivery(notification_id=n.id, channel=ch, status="sent", provider_reference=ref))
        except NotImplementedError as e:
            db.add(NotificationDelivery(notification_id=n.id, channel=ch, status="skipped", error=str(e)))
        except Exception as e:  # provider failure must not break the business operation
            log.exception("notification delivery failed")
            db.add(NotificationDelivery(notification_id=n.id, channel=ch, status="failed", error=str(e)[:500]))
    return n


def send_code(user: User, channel: str, purpose: str, code: str) -> None:
    """Send an OTP / reset token via the configured provider (log provider in development)."""
    try:
        _provider(channel).send(user, f"{settings.APP_NAME}: {purpose}", f"Your {settings.APP_NAME} code: {code}")
    except NotImplementedError:
        if not settings.is_production:
            log.warning("[dev] %s code for user %s via %s: %s", purpose, user.id, channel, code)
