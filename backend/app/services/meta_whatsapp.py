"""WhatsApp delivery via Meta's WhatsApp Cloud API (no middleman).

Business-initiated WhatsApp messages must use a template that Meta has
approved, so every alert is sent as ``type=template`` with positional
body parameters ({{1}}, {{2}}, ...).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

GRAPH_BASE_URL = "https://graph.facebook.com"
HELLO_WORLD = ("hello_world", "en_US")  # pre-approved on every WhatsApp account
_TIMEOUT = httpx.Timeout(15.0, connect=10.0)


@dataclass
class SendResult:
    ok: bool
    message_id: str | None = None
    error_code: str | None = None
    error: str | None = None


def is_configured() -> bool:
    s = get_settings()
    return bool(s.META_WA_ACCESS_TOKEN and s.META_WA_PHONE_NUMBER_ID)


def clean_param(value: object, max_len: int = 300) -> str:
    """Meta rejects template parameters containing new lines, tabs or more
    than four consecutive spaces, and empty values."""
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text or "-"


def build_payload(to_digits: str, template: str, params: list[str], lang: str) -> dict:
    payload: dict = {
        "messaging_product": "whatsapp",
        "to": to_digits,
        "type": "template",
        "template": {"name": template, "language": {"code": lang}},
    }
    if params:
        payload["template"]["components"] = [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": clean_param(p)} for p in params],
            }
        ]
    return payload


def send_template(
    to_digits: str,
    template: str,
    params: list[str],
    *,
    lang: str | None = None,
    client: httpx.Client | None = None,
) -> SendResult:
    """Send one template message. Never raises; failures come back in SendResult."""
    s = get_settings()
    if not is_configured():
        return SendResult(ok=False, error_code="not_configured", error="META_WA_ACCESS_TOKEN / META_WA_PHONE_NUMBER_ID not set")

    if s.META_WA_USE_HELLO_WORLD:
        template, lang, params = HELLO_WORLD[0], HELLO_WORLD[1], []

    url = f"{GRAPH_BASE_URL}/{s.META_WA_API_VERSION}/{s.META_WA_PHONE_NUMBER_ID}/messages"
    payload = build_payload(to_digits, template, params, lang or s.META_WA_TEMPLATE_LANG)
    headers = {"Authorization": f"Bearer {s.META_WA_ACCESS_TOKEN}"}

    owns_client = client is None
    http = client or httpx.Client(timeout=_TIMEOUT)
    try:
        resp = http.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("WhatsApp (Meta) request failed for %s: %s", to_digits, exc)
        return SendResult(ok=False, error_code="network", error=str(exc))
    finally:
        if owns_client:
            http.close()

    try:
        data = resp.json()
    except ValueError:
        data = {}

    if resp.status_code >= 400 or "error" in data:
        err = data.get("error", {}) if isinstance(data, dict) else {}
        details = (err.get("error_data") or {}).get("details")
        message = err.get("message") or resp.text[:500]
        if details:
            message = f"{message} ({details})"
        code = str(err.get("code") or resp.status_code)
        logger.warning("WhatsApp (Meta) rejected message to %s: [%s] %s", to_digits, code, message)
        return SendResult(ok=False, error_code=code, error=message)

    messages = data.get("messages") or [{}]
    return SendResult(ok=True, message_id=messages[0].get("id"))
