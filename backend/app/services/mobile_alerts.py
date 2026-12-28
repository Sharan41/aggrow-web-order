"""WhatsApp / SMS alerts for order workflow events.

* Alerts are queued on the SQLAlchemy session and only sent **after the
  transaction commits**, so nobody is alerted about a change that was rolled back.
* Sending happens on a small background thread pool, so the web request is
  never slowed down by WhatsApp / SMS.
* Every attempt is written to ``outbound_messages`` (sent / failed / skipped),
  and Meta's delivery webhook later updates it to delivered / read / failed.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services import meta_whatsapp
from app.services.phone import to_e164, to_e164_digits

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Template catalogue. Names and parameter order must match the templates
# submitted in WhatsApp Manager (see docs/WHATSAPP_SETUP.md).
# ---------------------------------------------------------------------------
TEMPLATES: dict[str, dict] = {
    "order_submitted": {
        "template": "order_new_for_review",
        "params": ["order no", "branch / customer", "summary"],
    },
    "order_ho_forwarded": {
        "template": "order_for_admin_review",
        "params": ["order no", "branch / customer", "head office user", "summary"],
    },
    "order_admin_forwarded": {
        "template": "order_sent_to_factory",
        "params": ["order no", "branch / customer", "admin user", "summary"],
    },
    "order_factory_responded": {
        "template": "order_factory_responded",
        "params": ["order no", "branch / customer", "summary"],
    },
    "order_completed_customer": {
        "template": "order_completed",
        "params": ["order no", "summary"],
    },
    "order_rejected": {
        "template": "order_rejected",
        "params": ["order no", "branch / customer", "summary", "rejected by"],
    },
}


@dataclass
class _Recipient:
    user_id: int | None
    name: str
    mobile: str | None


@dataclass
class Alert:
    event: str
    params: list[str]
    body: str  # plain-text version for SMS / Twilio
    order_id: int | None = None
    recipients: list[_Recipient] = field(default_factory=list)

    @property
    def template(self) -> str:
        return TEMPLATES[self.event]["template"]


_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mobile-alerts")
_sync_mode = False  # tests switch this on to send inline


def set_sync_mode(enabled: bool) -> None:
    global _sync_mode
    _sync_mode = enabled


def channels_enabled() -> bool:
    s = get_settings()
    return s.WHATSAPP_ENABLED or s.SMS_ENABLED


def queue_alert(db: Session, users, event_name: str, params: list, body: str, order_id: int | None) -> None:
    """Queue an alert for *users*; it is sent once *db* commits."""
    if event_name not in TEMPLATES:
        raise ValueError(f"Unknown alert event: {event_name}")
    s = get_settings()
    if not channels_enabled() or event_name not in s.mobile_alert_events:
        return
    expected = len(TEMPLATES[event_name]["params"])
    if len(params) != expected:
        raise ValueError(f"{event_name} expects {expected} params, got {len(params)}")
    seen: dict[int, _Recipient] = {}
    for u in users:
        if u is None or not getattr(u, "active", True):
            continue
        seen[u.id] = _Recipient(user_id=u.id, name=u.name, mobile=u.mobile_number)
    if not seen:
        return
    alert = Alert(
        event=event_name,
        params=[meta_whatsapp.clean_param(p) for p in params],
        body=body,
        order_id=order_id,
        recipients=list(seen.values()),
    )
    db.info.setdefault("pending_mobile_alerts", []).append(alert)


@event.listens_for(Session, "after_commit")
def _dispatch_after_commit(session: Session) -> None:
    pending = session.info.pop("pending_mobile_alerts", None)
    if not pending:
        return
    if _sync_mode:
        deliver(pending)
    else:
        _executor.submit(_safe_deliver, pending)


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    session.info.pop("pending_mobile_alerts", None)


def _safe_deliver(alerts: list[Alert]) -> None:
    try:
        deliver(alerts)
    except Exception:  # pragma: no cover - never let a thread die silently
        logger.exception("Mobile alert delivery crashed")


def deliver(alerts: list[Alert]) -> None:
    s = get_settings()
    for alert in alerts:
        for r in alert.recipients:
            if s.WHATSAPP_ENABLED:
                _send_whatsapp(alert, r)
            if s.SMS_ENABLED:
                _send_sms(alert, r)


def _send_whatsapp(alert: Alert, r: _Recipient) -> None:
    s = get_settings()
    provider = (s.WHATSAPP_PROVIDER or "meta").lower()
    digits = to_e164_digits(r.mobile)
    if not digits:
        _log("whatsapp", provider, alert, r, r.mobile or "", "skipped", None, "no_number",
             "No valid mobile number on this user's profile")
        return
    if provider == "meta":
        res = meta_whatsapp.send_template(digits, alert.template, alert.params)
        template = meta_whatsapp.HELLO_WORLD[0] if s.META_WA_USE_HELLO_WORLD else alert.template
        _log("whatsapp", "meta", alert, r, digits, "sent" if res.ok else "failed",
             res.message_id, res.error_code, res.error, template=template)
    else:
        from app.services.whatsapp import send_whatsapp_one

        ok, sid, err = send_whatsapp_one(digits, alert.body)
        _log("whatsapp", "twilio", alert, r, digits, "sent" if ok else "failed", sid, None if ok else "twilio", err)


def _send_sms(alert: Alert, r: _Recipient) -> None:
    from app.services.sms import send_sms_one

    number = to_e164(r.mobile)
    if not number:
        _log("sms", "twilio", alert, r, r.mobile or "", "skipped", None, "no_number",
             "No valid mobile number on this user's profile")
        return
    ok, sid, err = send_sms_one(number, alert.body)
    _log("sms", "twilio", alert, r, number, "sent" if ok else "failed", sid, None if ok else "twilio", err)


def _log(channel, provider, alert, r, to_number, status, msg_id, error_code, error, template=None) -> None:
    if status != "sent":
        logger.warning("[%s/%s] %s to %s (%s): %s", channel, provider, alert.event, r.name, to_number, error)
    else:
        logger.info("[%s/%s] %s sent to %s (%s) id=%s", channel, provider, alert.event, r.name, to_number, msg_id)
    try:
        from app.core.db import SessionLocal
        from app.models import OutboundMessage

        with SessionLocal() as db:
            db.add(
                OutboundMessage(
                    channel=channel,
                    provider=provider,
                    event=alert.event,
                    template=template or (alert.template if channel == "whatsapp" else None),
                    user_id=r.user_id,
                    order_id=alert.order_id,
                    to_number=to_number[:32],
                    status=status,
                    provider_message_id=msg_id,
                    error_code=error_code,
                    error=error,
                )
            )
            db.commit()
    except Exception:
        # The alert itself already went out; a missing table (migration not
        # run yet) must not break anything.
        logger.exception("Could not write outbound_messages row")
