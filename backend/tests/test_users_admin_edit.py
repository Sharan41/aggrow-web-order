"""Editing an Admin user (e.g. their mobile number) must work without changing the role."""
from tests.conftest import auth


def test_admin_mobile_can_be_edited_when_role_unchanged(client, seed, tokens):
    admin_id = seed["admin"].id
    r = client.patch(f"/users/{admin_id}", headers=auth(tokens["admin"]),
                     json={"mobile_number": "+971500000000", "role": "ADMIN"})
    assert r.status_code == 200, r.text
    assert r.json()["mobile_number"] == "+971500000000"
    assert r.json()["role"] == "ADMIN"


def test_admin_cannot_be_demoted_via_api(client, seed, tokens):
    r = client.patch(f"/users/{seed['admin'].id}", headers=auth(tokens["admin"]), json={"role": "CUSTOMER"})
    assert r.status_code == 403


def test_other_user_cannot_be_promoted_to_admin(client, seed, tokens):
    r = client.patch(f"/users/{seed['ho'].id}", headers=auth(tokens["admin"]), json={"role": "ADMIN"})
    assert r.status_code == 403


def test_non_admin_role_change_still_works(client, seed, tokens):
    r = client.patch(f"/users/{seed['ho'].id}", headers=auth(tokens["admin"]), json={"role": "FACTORY"})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "FACTORY"
