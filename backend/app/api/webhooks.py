"""Meta WhatsApp webhook: delivery-status updates for messages we sent.

Configure in Meta for Developers > your app > WhatsApp > Configuration:
  Callback URL : https://<backend-host>/webhooks/whatsapp
  Verify token : value of META_WA_WEBHOOK_VERIFY_TOKEN
  Subscribe to : messages
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.models import OutboundMessage

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

_RANK = {"sent": 1, "delivered": 2, "read": 3}


@router.get("/whatsapp", response_class=PlainTextResponse)
def verify_whatsapp_webhook(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
) -> str:
    expected = get_settings().META_WA_WEBHOOK_VERIFY_TOKEN
    if mode == "subscribe" and expected and hmac.compare_digest(token, expected):
        return challenge
    raise HTTPException(status_code=403, detail="Verification failed")


def _signature_ok(secret: str, body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, header.split("=", 1)[1])


def apply_status_update(db: Session, status: dict) -> bool:
    """Update one outbound_messages row from a Meta status object. Returns True if matched."""
    msg_id = status.get("id")
    new_status = status.get("status")
    if not msg_id or not new_status:
        return False
    row = db.execute(
        select(OutboundMessage).where(OutboundMessage.provider_message_id == msg_id)
    ).scalar_one_or_none()
    if row is None:
        return False
    if new_status == "failed":
        row.status = "failed"
        errors = status.get("errors") or [{}]
        err = errors[0]
        row.error_code = str(err.get("code") or "")[:32] or None
        details = (err.get("error_data") or {}).get("details")
        row.error = " – ".join(x for x in (err.get("title") or err.get("message"), details) if x) or None
    elif _RANK.get(new_status, 0) > _RANK.get(row.status, 0):
        # webhooks can arrive out of order: never move read back to delivered
        row.status = new_status
    return True


@router.post("/whatsapp")
async def receive_whatsapp_webhook(request: Request, db: Session = Depends(get_db)) -> dict:
    body = await request.body()
    secret = get_settings().META_WA_APP_SECRET
    if secret and not _signature_ok(secret, body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="Bad signature")
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON") from None

    updated = 0
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for st in value.get("statuses", []) or []:
                if apply_status_update(db, st):
                    updated += 1
            # Staff replies to the alert number are not handled; just note them.
            for m in value.get("messages", []) or []:
                logger.info("Incoming WhatsApp message from %s ignored", m.get("from"))
    if updated:
        db.commit()
    return {"ok": True, "updated": updated}
