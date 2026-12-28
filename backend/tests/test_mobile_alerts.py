"""WhatsApp (Meta Cloud API) alerts: sending, logging, webhook, delivery log."""
import hashlib
import hmac
import json

import httpx
import pytest

from app.core.config import get_settings
from app.models import OutboundMessage
from app.services import meta_whatsapp, mobile_alerts
from app.services.phone import to_e164, to_e164_digits
from tests.conftest import auth


# --- helpers -----------------------------------------------------------------

@pytest.fixture
def wa_on(monkeypatch):
    """Turn WhatsApp (Meta) on, send inline, and capture outgoing messages."""
    s = get_settings()
    monkeypatch.setattr(s, "WHATSAPP_ENABLED", True)
    monkeypatch.setattr(s, "SMS_ENABLED", False)
    monkeypatch.setattr(s, "WHATSAPP_PROVIDER", "meta")
    monkeypatch.setattr(s, "META_WA_ACCESS_TOKEN", "test-token")
    monkeypatch.setattr(s, "META_WA_PHONE_NUMBER_ID", "1234567890")
    monkeypatch.setattr(s, "META_WA_USE_HELLO_WORLD", False)
    monkeypatch.setattr(s, "MOBILE_ALERT_EVENTS", "order_submitted,order_ho_forwarded,order_admin_forwarded")
    mobile_alerts.set_sync_mode(True)
    sent = []
    counter = {"n": 0}

    def fake_send(to, template, params, lang=None, client=None):
        counter["n"] += 1
        sent.append({"to": to, "template": template, "params": params})
        return meta_whatsapp.SendResult(ok=True, message_id=f"wamid.{counter['n']}")

    monkeypatch.setattr(meta_whatsapp, "send_template", fake_send)
    yield sent
    mobile_alerts.set_sync_mode(False)


def _give_numbers(db, seed):
    seed["ho"].mobile_number = "9840000001"
    seed["admin"].mobile_number = "+91 98400 00002"
    seed["factory"].mobile_number = "09840000003"
    seed["customer"].mobile_number = "9840000004"
    db.commit()


def _create_and_submit(client, seed, tokens):
    pid = seed["product"].id
    r = client.post(
        "/orders",
        headers=auth(tokens["customer"]),
        json={"items": [{"product_id": pid, "size_label": "30ml", "qty": 2}]},
    )
    assert r.status_code == 201, r.text
    oid = r.json()["id"]
    r = client.post(f"/orders/{oid}/submit", headers=auth(tokens["customer"]))
    assert r.status_code == 200, r.text
    return oid


def _forward_to_factory(client, seed, tokens, oid):
    pid = seed["product"].id
    r = client.patch(f"/orders/{oid}/ho", headers=auth(tokens["ho"]),
                     json={"items": [{"product_id": pid, "size_label": "30ml", "qty": 2}]})
    assert r.status_code == 200, r.text
    assert client.post(f"/orders/{oid}/forward", headers=auth(tokens["ho"])).status_code == 200
    assert client.post(f"/orders/{oid}/admin-forward", headers=auth(tokens["admin"])).status_code == 200


# --- pure helpers ------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("9876543210", "919876543210"),
    ("09876543210", "919876543210"),
    ("+91 98765 43210", "919876543210"),
    ("whatsapp:+919876543210", "919876543210"),
    ("+971501234567", "971501234567"),
    ("", None),
    ("123", None),
    (None, None),
])
def test_phone_normalisation(raw, expected):
    assert to_e164_digits(raw) == expected


def test_to_e164_has_plus():
    assert to_e164("9876543210") == "+919876543210"


def test_clean_param_strips_newlines_and_empty():
    assert meta_whatsapp.clean_param("a\nb\t c") == "a b c"
    assert meta_whatsapp.clean_param("x      y") == "x y"
    assert meta_whatsapp.clean_param("") == "-"
    assert meta_whatsapp.clean_param(125) == "125"


def test_payload_shape():
    p = meta_whatsapp.build_payload("919876543210", "order_new_for_review", ["1", "B", "S"], "en")
    assert p["messaging_product"] == "whatsapp"
    assert p["type"] == "template"
    assert p["template"]["name"] == "order_new_for_review"
    assert p["template"]["language"] == {"code": "en"}
    assert [x["text"] for x in p["template"]["components"][0]["parameters"]] == ["1", "B", "S"]


def test_every_event_has_a_template():
    assert set(mobile_alerts.TEMPLATES) == {
        "order_submitted", "order_ho_forwarded", "order_admin_forwarded",
        "order_factory_responded", "order_completed_customer", "order_rejected",
    }


# --- Meta HTTP call (mocked transport) ---------------------------------------

def _configure_meta(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "META_WA_ACCESS_TOKEN", "tok")
    monkeypatch.setattr(s, "META_WA_PHONE_NUMBER_ID", "555")
    monkeypatch.setattr(s, "META_WA_API_VERSION", "v25.0")
    monkeypatch.setattr(s, "META_WA_USE_HELLO_WORLD", False)


def test_send_template_success(monkeypatch):
    _configure_meta(monkeypatch)
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"messages": [{"id": "wamid.ABC"}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        res = meta_whatsapp.send_template("919876543210", "order_new_for_review", ["1", "B", "S"], client=c)
    assert res.ok and res.message_id == "wamid.ABC"
    assert seen["url"] == "https://graph.facebook.com/v25.0/555/messages"
    assert seen["auth"] == "Bearer tok"
    assert seen["body"]["to"] == "919876543210"


def test_send_template_error_is_returned_not_raised(monkeypatch):
    _configure_meta(monkeypatch)

    def handler(request):
        return httpx.Response(400, json={"error": {"message": "Template name does not exist",
                                                    "code": 132001, "error_data": {"details": "x"}}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        res = meta_whatsapp.send_template("919876543210", "nope", [], client=c)
    assert not res.ok
    assert res.error_code == "132001"
    assert "Template name does not exist" in res.error


def test_hello_world_mode_overrides_template(monkeypatch):
    _configure_meta(monkeypatch)
    monkeypatch.setattr(get_settings(), "META_WA_USE_HELLO_WORLD", True)
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"messages": [{"id": "wamid.H"}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        meta_whatsapp.send_template("919876543210", "order_new_for_review", ["1", "2", "3"], client=c)
    assert seen["body"]["template"] == {"name": "hello_world", "language": {"code": "en_US"}}


def test_not_configured(monkeypatch):
    monkeypatch.setattr(get_settings(), "META_WA_ACCESS_TOKEN", "")
    res = meta_whatsapp.send_template("919876543210", "x", [])
    assert not res.ok and res.error_code == "not_configured"


# --- workflow integration ----------------------------------------------------

def test_three_stage_alerts_go_to_the_right_people(client, db, seed, tokens, wa_on):
    _give_numbers(db, seed)
    oid = _create_and_submit(client, seed, tokens)

    # Stage 1: only Head Office
    assert [m["to"] for m in wa_on] == ["919840000001"]
    assert wa_on[0]["template"] == "order_new_for_review"
    assert wa_on[0]["params"][0] == str(oid)
    assert wa_on[0]["params"][1] == "Cust"

    _forward_to_factory(client, seed, tokens, oid)
    # Stage 2: Admin, Stage 3: Factory
    assert [(m["template"], m["to"]) for m in wa_on[1:]] == [
        ("order_for_admin_review", "919840000002"),
        ("order_sent_to_factory", "919840000003"),
    ]
    assert wa_on[1]["params"][2] == "HO"      # forwarded by
    assert wa_on[2]["params"][2] == "Admin"   # forwarded by

    rows = db.query(OutboundMessage).order_by(OutboundMessage.id).all()
    assert [r.status for r in rows] == ["sent", "sent", "sent"]
    assert [r.provider_message_id for r in rows] == ["wamid.1", "wamid.2", "wamid.3"]
    assert all(r.order_id == oid for r in rows)


def test_disabled_events_are_not_sent(client, db, seed, tokens, wa_on, monkeypatch):
    monkeypatch.setattr(get_settings(), "MOBILE_ALERT_EVENTS", "order_admin_forwarded")
    _give_numbers(db, seed)
    oid = _create_and_submit(client, seed, tokens)
    assert wa_on == []
    _forward_to_factory(client, seed, tokens, oid)
    assert [m["template"] for m in wa_on] == ["order_sent_to_factory"]


def test_user_without_number_is_logged_as_skipped(client, db, seed, tokens, wa_on):
    _create_and_submit(client, seed, tokens)  # nobody has a number
    assert wa_on == []
    row = db.query(OutboundMessage).one()
    assert row.status == "skipped" and row.error_code == "no_number"
    assert row.user_id == seed["ho"].id


def test_nothing_sent_when_whatsapp_off(client, db, seed, tokens, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "WHATSAPP_ENABLED", False)
    monkeypatch.setattr(s, "SMS_ENABLED", False)
    called = []
    monkeypatch.setattr(meta_whatsapp, "send_template", lambda *a, **k: called.append(a))
    mobile_alerts.set_sync_mode(True)
    try:
        _give_numbers(db, seed)
        _create_and_submit(client, seed, tokens)
    finally:
        mobile_alerts.set_sync_mode(False)
    assert called == []
    assert db.query(OutboundMessage).count() == 0


def test_rolled_back_change_sends_nothing(db, seed, wa_on):
    _give_numbers(db, seed)
    mobile_alerts.queue_alert(db, [seed["ho"]], "order_submitted", [1, "X", "Y"], "body", None)
    db.rollback()
    db.commit()
    assert wa_on == []


def test_param_count_is_checked(db, seed, wa_on):
    with pytest.raises(ValueError):
        mobile_alerts.queue_alert(db, [seed["ho"]], "order_submitted", [1, "X"], "body", None)


def test_failed_send_is_logged(client, db, seed, tokens, wa_on, monkeypatch):
    monkeypatch.setattr(
        meta_whatsapp, "send_template",
        lambda *a, **k: meta_whatsapp.SendResult(ok=False, error_code="131030", error="Recipient not in allowed list"),
    )
    _give_numbers(db, seed)
    _create_and_submit(client, seed, tokens)
    row = db.query(OutboundMessage).one()
    assert row.status == "failed" and row.error_code == "131030"


# --- webhook -----------------------------------------------------------------

def test_webhook_verification(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "META_WA_WEBHOOK_VERIFY_TOKEN", "secret-verify")
    r = client.get("/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "secret-verify", "hub.challenge": "42"})
    assert r.status_code == 200 and r.text == "42"
    r = client.get("/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"})
    assert r.status_code == 403


def _status_payload(msg_id, status, errors=None):
    st = {"id": msg_id, "status": status, "timestamp": "1700000000", "recipient_id": "919840000001"}
    if errors:
        st["errors"] = errors
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "x", "changes": [{"field": "messages", "value": {"statuses": [st]}}]}]}


def test_webhook_updates_delivery_status(client, db, seed, tokens, wa_on, monkeypatch):
    monkeypatch.setattr(get_settings(), "META_WA_APP_SECRET", "")
    _give_numbers(db, seed)
    _create_and_submit(client, seed, tokens)

    assert client.post("/webhooks/whatsapp", json=_status_payload("wamid.1", "read")).json()["updated"] == 1
    # an out-of-order "delivered" must not downgrade "read"
    client.post("/webhooks/whatsapp", json=_status_payload("wamid.1", "delivered"))
    db.expire_all()
    assert db.query(OutboundMessage).one().status == "read"

    client.post("/webhooks/whatsapp", json=_status_payload(
        "wamid.1", "failed", [{"code": 131042, "title": "Business eligibility payment issue"}]))
    db.expire_all()
    row = db.query(OutboundMessage).one()
    assert row.status == "failed" and row.error_code == "131042"
    assert "payment" in row.error


def test_webhook_signature_checked_when_secret_set(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "META_WA_APP_SECRET", "app-secret")
    body = json.dumps(_status_payload("wamid.none", "sent")).encode()
    assert client.post("/webhooks/whatsapp", content=body,
                       headers={"Content-Type": "application/json"}).status_code == 401
    sig = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
    r = client.post("/webhooks/whatsapp", content=body,
                    headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})
    assert r.status_code == 200


# --- delivery log endpoint -----------------------------------------------------

def test_delivery_log_admin_only(client, db, seed, tokens, wa_on):
    _give_numbers(db, seed)
    oid = _create_and_submit(client, seed, tokens)
    r = client.get("/notifications/delivery-log", headers=auth(tokens["admin"]))
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1 and rows[0]["order_id"] == oid and rows[0]["user_name"] == "HO"
    assert client.get("/notifications/delivery-log", headers=auth(tokens["customer"])).status_code == 403
    assert client.get("/notifications/delivery-log", headers=auth(tokens["factory"])).status_code == 403
