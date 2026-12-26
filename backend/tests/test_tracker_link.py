"""The work tracker button (Admin) and the PAN that links from the tracker are matched on."""

import pytest
from fastapi import HTTPException

from app.api.admin import _tracker_url
from app.api.auth import client_pan
from app.models import Client


def test_tracker_url_is_https_only():
    assert _tracker_url(" https://tracker.example.com/login?next=/ ") == "https://tracker.example.com"
    assert _tracker_url("tracker.example.com:8443") == "https://tracker.example.com:8443"
    assert _tracker_url("") is None
    for bad in ("http://tracker.example.com", "javascript:alert(1)", "https://", "tracker", "https://a@b.example.com", "https://x.example.com:abc"):
        with pytest.raises(HTTPException):
            _tracker_url(bad)


def test_pan_comes_from_the_gstin_when_none_is_entered():
    assert client_pan(Client(name="a", gstin="29abcde1234f1z5")) == "ABCDE1234F"
    assert client_pan(Client(name="a", gstin="29ABCDE1234F1Z5", pan="zzzzz9999z")) == "ZZZZZ9999Z"
    assert client_pan(Client(name="a")) is None


def test_only_a_firm_admin_sets_it_and_staff_see_it():
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    pw = "ChangeMe-2026!"
    adm, stf = ({"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": e, "password": pw}).json()["token"]}
                for e in ("admin@sreshta.local", "staff@sreshta.local"))
    assert c.patch("/api/admin/firm", headers=stf, json={"tracker_url": "https://tracker.example.com"}).status_code == 403
    assert c.patch("/api/admin/firm", headers=adm, json={"tracker_url": "http://tracker.example.com"}).status_code == 400
    assert c.patch("/api/admin/firm", headers=adm, json={"tracker_url": "https://tracker.example.com/login"}).status_code == 200
    me = c.get("/api/auth/me", headers=stf).json()
    assert me["firm"]["tracker_url"] == "https://tracker.example.com"
    assert all("pan" in x for x in me["clients"])
    assert "tracker_url" not in c.get("/api/branding?firm=sreshta").json()  # the public login page doesn't show it
    c.patch("/api/admin/firm", headers=adm, json={"tracker_url": ""})
    assert c.get("/api/auth/me", headers=stf).json()["firm"]["tracker_url"] is None
