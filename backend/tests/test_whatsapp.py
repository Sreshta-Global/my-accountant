"""Bills by WhatsApp: whose they are, that a set of photos is one batch, and that nothing private leaks."""

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import db_session
from app.main import app
from app.portal import whatsapp
from tests.test_portal import PDF, _staff

JPG = b"\xff\xd8\xff" + b"photo"


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def admin(c):
    return _staff(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def staff(c):
    return _staff(c, "staff@sreshta.local")


@pytest.fixture(scope="module")
def firm(c, admin):
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Chat One"}).json()["id"]
    assert c.post(f"/api/clients/{cid}/contacts", headers=admin, json={"name": "Ravi", "mobile": "98450 11111"}).status_code == 200
    r = c.put("/api/admin/whatsapp", headers=admin, json={"number": "98450 99999", "authkey": "sample-auth-key-1"})
    assert r.status_code == 200 and "sample-auth-key-1" not in r.text, r.text
    assert "key" not in c.get("/api/admin/whatsapp", headers=admin).json()
    return {"id": cid, "key": {"X-Webhook-Key": r.json()["key"]}}


@pytest.fixture
def world(monkeypatch):
    """The files on WhatsApp's side, and the replies sent."""
    w = {"files": {}, "sent": []}

    def fetch(url, authkey):
        if url not in w["files"]:
            raise whatsapp.NotFetched("not there")
        return w["files"][url]

    monkeypatch.setattr(whatsapp, "fetch", fetch)
    monkeypatch.setattr(whatsapp, "send", lambda number, phone, key, msg: w["sent"].append((number, phone, msg)))
    return w


def _in(c, firm, w, n, data, phone="919845011111", kind="image", **kw):
    url = f"https://files.example.com/{n}"
    w["files"][url] = data
    r = c.post("/api/hooks/whatsapp", headers=firm["key"], json={"customerNumber": phone, "customerName": "Ravi K", "contentType": kind, "uuid": n, "url": url, **kw})
    assert r.status_code == 200, r.text
    return r.json()["taken"]


def _take(quiet=True):
    with db_session(platform_admin=True) as db:
        fid = db.scalar(text("SELECT firm_id FROM wa_accounts"))
        if quiet:
            db.execute(text("UPDATE wa_messages SET created_at = created_at - interval '2 minutes' WHERE status = 'new'"))
    return whatsapp.take(fid)


def _items(c, admin):
    return c.get("/api/mail-items", headers=admin).json()


def test_photos_sent_together_are_one_batch_with_one_reply(c, admin, firm, world):
    assert _in(c, firm, world, "a1", JPG + b"1") and _in(c, firm, world, "a2", JPG + b"2")
    assert _in(c, firm, world, "a3", PDF, kind="document", filename="bill.pdf", caption="December")
    assert not _in(c, firm, world, "a3", PDF, kind="document")  # told twice
    assert _take(quiet=False) == 0  # more may still come
    assert _take() == 1 and _take() == 0
    f = {x["name"]: x for x in c.get(f"/api/clients/{firm['id']}/portal/folders", headers=admin).json()["folders"]}["Bills by WhatsApp"]
    docs = c.get(f"/api/clients/{firm['id']}/portal/files?folder_id={f['id']}", headers=admin).json()
    assert len(docs) == 3 and {d["via"] for d in docs} == {"whatsapp"} and "bill.pdf" in {d["filename"] for d in docs}
    assert world["sent"] == [("919845099999", "919845011111", "Thank you. We received 3 files.")]
    assert _items(c, admin)["recent"][0]["text"] == "December"


def test_an_unknown_number_waits_and_gets_no_reply(c, admin, firm, world):
    _in(c, firm, world, "b1", PDF + b"b", phone="919845022222", kind="document", filename="u.pdf")
    _take()
    w = _items(c, admin)["waiting"][0]
    assert (w["via"], w["sender"], w["reason"]) == ("whatsapp", "919845022222", "unknown") and world["sent"] == []
    r = c.post(f"/api/mail-items/{w['id']}/file", headers=admin, json={"client_id": firm["id"], "remember": True})
    assert r.json()["files"] == 1, r.text
    assert "919845022222" in {k["mobile"] for k in c.get(f"/api/clients/{firm['id']}/contacts", headers=admin).json()["contacts"]}


def test_a_file_that_cannot_be_fetched_is_tried_again_then_told(c, admin, firm, world):
    _in(c, firm, world, "c1", PDF + b"c", kind="document", filename="late.pdf")
    kept = world["files"].copy()
    world["files"].clear()
    assert _take() == 0
    world["files"].update(kept)
    assert _take() == 1 and "1 file." in world["sent"][-1][2]
    _in(c, firm, world, "c2", b"MZ", kind="document", filename="run.exe")
    _in(c, firm, world, "c3", PDF, kind="document", filename="gone.pdf")
    world["files"].pop("https://files.example.com/c3")
    assert [_take() for _ in range(whatsapp.TRIES)][-1] == 1
    assert world["sent"][-1][2].startswith("2 files could not be opened")
    assert {p["filename"] for p in _items(c, admin)["recent"][0]["problems"]} == {"run.exe", "gone.pdf"}


def test_only_files_are_kept_from_what_is_said_on_the_number(c, firm, world):
    for body in ({"customerNumber": "919845011111", "contentType": "text", "text": "private", "uuid": "t1"},
                 {"customerNumber": "919845011111", "contentType": "image", "direction": "outbound", "uuid": "t2"},
                 {"eventName": "delivered", "uuid": "t3"}, [], None, "x"):
        r = c.post("/api/hooks/whatsapp", headers=firm["key"], json=body)
        assert r.status_code == 200 and r.json()["taken"] is False
    assert c.post("/api/hooks/whatsapp", headers=firm["key"], content=b"not json").status_code == 200
    with db_session(platform_admin=True) as db:
        assert db.scalar(text("SELECT count(*) FROM wa_messages WHERE message_id LIKE 't%'")) == 0


def test_the_nested_form_is_understood():
    m = whatsapp.read({"customer_number": "919845011111", "messages": json.dumps([{"id": "wamid.1", "type": "document", "from": "919845011111",
                       "document": {"filename": "x.pdf", "caption": "hi", "url": "https://a.example.com/x"}}])})
    assert (m["message_id"], m["filename"], m["caption"], m["url"]) == ("wamid.1", "x.pdf", "hi", "https://a.example.com/x")


def test_keys_and_addresses_are_guarded(c, admin, staff, firm, monkeypatch):
    for h in ({}, {"X-Webhook-Key": "mah_wrong"}, admin):
        assert c.post("/api/hooks/whatsapp", headers=h, json={}).status_code == 401
    assert c.post("/api/hooks/whatsapp", headers=firm["key"], content=b"x" * 300_000).status_code == 413
    for method in ("GET", "PUT", "PATCH", "DELETE"):
        assert c.request(method, "/api/admin/whatsapp", headers=staff, json={"number": "9845099999", "authkey": "sample-auth-key-1", "reply": True}).status_code == 403
    monkeypatch.setattr(whatsapp.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("10.0.0.4", 443))])
    for url in ("https://db.example.com/x", "http://files.example.com/x", "file:///etc/passwd", "https://files.example.com:5432/x"):
        with pytest.raises(whatsapp.NotFetched):
            whatsapp.fetch(url, "k")
    old = firm["key"]
    new = c.put("/api/admin/whatsapp", headers=admin, json={"number": "9845099999", "authkey": "sample-auth-key-2"}).json()["key"]
    assert c.post("/api/hooks/whatsapp", headers=old, json={}).status_code == 401
    assert c.post("/api/hooks/whatsapp", headers={"X-Webhook-Key": new}, json={}).status_code == 200
    assert whatsapp.QUIET > timedelta(0) and c.delete("/api/admin/whatsapp", headers=admin).status_code == 200
