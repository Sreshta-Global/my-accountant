"""The clients' login: who can get in, and that nothing of the staff's or of another company is ever reachable."""

import io
import re

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import app
from app.portal import files
from app.portal.auth import MAX_FAILED

STAFF_PW = "ChangeMe-2026!"
PW = "Client-Portal-77"
PDF = b"%PDF-1.4\nsecret balance sheet\n%%EOF"


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _staff(c, email):
    return _h(c.post("/api/auth/login", json={"email": email, "password": STAFF_PW}).json()["token"])


@pytest.fixture(scope="module")
def admin(c):
    return _staff(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def staff(c):
    return _staff(c, "staff@sreshta.local")


@pytest.fixture(scope="module")
def two(c, admin):
    """Two companies of the same firm."""
    return [c.post("/api/admin/clients", headers=admin, json={"name": n}).json()["id"] for n in ("Portal Alpha", "Portal Beta")]


def _add(c, admin, cid, email, level):
    r = c.post(f"/api/clients/{cid}/portal/users", headers=admin, json={"name": "A person", "email": email, "level": level})
    assert r.status_code == 200, r.text
    return r.json()


def _join(c, key, mfa=False):
    r = c.post("/api/portal/welcome", json={"key": key, "password": PW})
    assert r.status_code == 200, r.text
    h = _h(r.json()["token"])
    secret = None
    if mfa:
        secret = c.post("/api/portal/mfa/setup", headers=h).json()["secret"]
        assert c.post("/api/portal/mfa/enable", headers=h, json={"code": pyotp.TOTP(secret).now()}).status_code == 200
    return h, secret


@pytest.fixture(scope="module")
def alpha_admin(c, admin, two):
    return _join(c, _add(c, admin, two[0], "owner@alpha.example.com", "admin")["invite_key"], mfa=True)[0]


@pytest.fixture(scope="module")
def alpha_staff(c, admin, two):
    return _join(c, _add(c, admin, two[0], "clerk@alpha.example.com", "staff")["invite_key"])[0]


@pytest.fixture(scope="module")
def beta_admin(c, admin, two):
    return _join(c, _add(c, admin, two[1], "owner@beta.example.com", "admin")["invite_key"], mfa=True)[0]


def _doc(c, h, cid, admin_only=True, name="coi.pdf", data=PDF):
    return c.post(f"/api/clients/{cid}/portal/docs", headers=h, data={"category": "Incorporation", "title": "COI", "admin_only": str(admin_only).lower()},
                  files={"file": (name, data)})


def _ask(c, h, cid, **kw):
    r = c.post(f"/api/clients/{cid}/portal/requests", headers=h, json={"title": "Bank statement", **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _routes():
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            yield method.upper(), path, re.sub(r"\{\w+\}", "1", path)


PUBLIC = {"/api/auth/login", "/api/branding", "/api/portal/welcome", "/api/portal/welcome/check", "/api/portal/shared", "/api/portal/shared/file",
          *(f"/api/portal/proposal{x}" for x in ("", "/logo", "/qr", "/quote", "/pdf", "/accept", "/decline"))}  # these open with the key in the link


def test_a_client_login_is_refused_by_every_staff_route(c, alpha_admin):
    checked = 0
    for method, path, url in _routes():
        if path.startswith("/api/portal/") or path in PUBLIC:
            continue
        got = c.request(method, url, headers=alpha_admin).status_code
        anon = c.request(method, url).status_code
        if anon == 401:
            assert got == 401, (method, path, got)
            checked += 1
    assert checked > 250


def test_a_staff_login_is_refused_by_every_client_route(c, admin):
    n = 0
    for method, path, url in _routes():
        if path.startswith("/api/portal/") and path not in PUBLIC:
            assert c.request(method, url, headers=admin).status_code == 401, (method, path)
            n += 1
    assert n >= 9


def test_client_admin_must_set_up_the_authenticator(c, admin, two):
    key = _add(c, admin, two[0], "new@alpha.example.com", "admin")["invite_key"]
    h, _ = _join(c, key)
    assert c.get("/api/portal/me", headers=h).json()["needs_mfa"] is True
    assert c.get(f"/api/portal/companies/{two[0]}/home", headers=h).status_code == 403
    assert c.post("/api/portal/welcome", json={"key": key, "password": PW}).status_code == 410  # the link works once
    secret = c.post("/api/portal/mfa/setup", headers=h).json()["secret"]
    assert c.post("/api/portal/mfa/enable", headers=h, json={"code": "000000"}).status_code == 400
    assert c.post("/api/portal/mfa/enable", headers=h, json={"code": pyotp.TOTP(secret).now()}).status_code == 200
    assert c.get(f"/api/portal/companies/{two[0]}/home", headers=h).status_code == 200
    assert c.post("/api/portal/mfa/setup", headers=h).status_code == 409  # can't be swapped by a stolen session
    body = {"email": "NEW@alpha.example.com", "password": PW}
    assert c.post("/api/auth/login", json=body).json() == {"mfa_required": True}
    r = c.post("/api/auth/login", json={**body, "totp": pyotp.TOTP(secret).now()}).json()
    assert r["portal"] is True and c.get("/api/portal/me", headers=_h(r["token"])).status_code == 200


def test_companies_are_kept_apart(c, admin, two, alpha_admin, beta_admin):
    a, b = two
    did = _doc(c, admin, b).json()["id"]
    rid = _ask(c, admin, b)
    assert c.get(f"/api/portal/companies/{b}/home", headers=alpha_admin).status_code == 404
    assert c.get(f"/api/portal/docs/{did}/file", headers=alpha_admin).status_code == 404
    assert c.delete(f"/api/portal/docs/{did}", headers=alpha_admin).status_code == 404
    assert c.post(f"/api/portal/requests/{rid}/files", headers=alpha_admin, files={"files": ("x.pdf", PDF)}).status_code == 404
    assert [x["id"] for x in c.get("/api/portal/me", headers=alpha_admin).json()["companies"]] == [a]
    r = c.get(f"/api/portal/docs/{did}/file", headers=beta_admin)
    assert r.content == PDF and r.headers["content-disposition"].startswith("attachment")
    assert c.delete(f"/api/portal/docs/{did}", headers=beta_admin).status_code == 403  # the firm's file


def test_client_staff_do_not_see_what_is_for_the_admin(c, admin, two, alpha_admin, alpha_staff):
    a = two[0]
    hidden, shown = _doc(c, admin, a).json()["id"], _doc(c, admin, a, admin_only=False).json()["id"]
    private = _ask(c, admin, a, title="Salary sheet", admin_only=True)
    home = c.get(f"/api/portal/companies/{a}/home", headers=alpha_staff).json()
    assert [d["id"] for d in home["folder"]] == [shown]
    assert private not in [r["id"] for r in home["requests"]]
    assert c.get(f"/api/portal/docs/{hidden}/file", headers=alpha_staff).status_code == 404
    assert c.post(f"/api/portal/requests/{private}/files", headers=alpha_staff, files={"files": ("x.pdf", PDF)}).status_code == 404
    assert c.get(f"/api/clients/{a}/portal/preview?level=staff", headers=admin).json() == home  # View as client is the same screen
    assert hidden in [d["id"] for d in c.get(f"/api/portal/companies/{a}/home", headers=alpha_admin).json()["folder"]]


def test_a_request_from_asking_to_accepting(c, admin, two, alpha_staff, alpha_admin):
    a = two[0]
    rid = _ask(c, admin, a, period="2026-01", due_on="2026-01-31")
    url = f"/api/portal/requests/{rid}/files"
    bad = [("run.exe", b"MZ"), ("page.html", b"<script>"), ("fake.pdf", b"<html>"), ("empty.pdf", b""), ("macro.xlsm", b"PK\x03\x04")]
    for name, data in bad:
        r = c.post(url, headers=alpha_staff, files=[("files", ("ok.pdf", PDF)), ("files", (name, data))])
        assert r.status_code == 400, name

    def req():
        return next(r for r in c.get(f"/api/portal/companies/{a}/home", headers=alpha_staff).json()["requests"] if r["id"] == rid)

    assert req()["files"] == [] and req()["overdue"]  # one bad file and none is kept
    assert c.post(url, headers=alpha_staff, files={"files": ("..\\..\\stmt.pdf", PDF)}).status_code == 200
    f = req()["files"][0]
    assert req()["status"] == "received" and f["filename"] == "stmt.pdf"
    assert c.get(f"/api/portal-docs/{f['id']}/file", headers=admin).content == PDF
    assert c.delete(f"/api/portal/docs/{f['id']}", headers=alpha_admin).status_code == 403  # someone else sent it
    assert c.patch(f"/api/portal-requests/{rid}", headers=admin, json={"status": "open", "reply": "Page 2 is missing"}).status_code == 200
    assert req()["reply"] == "Page 2 is missing"
    c.post(url, headers=alpha_staff, files={"files": ("full.pdf", PDF)})
    c.patch(f"/api/portal-requests/{rid}", headers=admin, json={"status": "accepted"})
    assert c.post(url, headers=alpha_staff, files={"files": ("late.pdf", PDF)}).status_code == 409
    assert c.delete(f"/api/portal/docs/{f['id']}", headers=alpha_staff).status_code == 403
    assert c.delete(f"/api/portal-requests/{rid}", headers=admin).status_code == 409
    r = c.post(f"/api/clients/{a}/portal/requests/copy", headers=admin, json={"from_period": "2026-01", "to_period": "2026-02"})
    assert r.json() == {"added": 1}
    copied = [x for x in c.get(f"/api/clients/{a}/portal", headers=admin).json()["requests"] if x["period"] == "2026-02"]
    assert copied[0]["due_on"] == "2026-02-28" and copied[0]["files"] == []
    r = c.post(f"/api/clients/{a}/portal/requests/copy", headers=admin, json={"from_period": "2026-01", "to_period": "2026-02"})
    assert r.json() == {"added": 0}


def test_a_document_shared_by_a_link(c, admin, two, alpha_admin, alpha_staff, beta_admin):
    a = two[0]
    did, open_id = _doc(c, admin, a, name="pan card.pdf").json()["id"], _doc(c, admin, a, admin_only=False).json()["id"]

    def get(key, path="/file"):
        return c.post(f"/api/portal/shared{path}", json={"key": key})

    for h in (alpha_staff, beta_admin):  # hidden from client staff; another company's
        assert c.post(f"/api/portal/docs/{did}/share", headers=h).status_code == 404
        assert c.delete(f"/api/portal/docs/{did}/share", headers=h).status_code == 404
    assert c.post(f"/api/portal/docs/{open_id}/share", headers=alpha_staff).status_code == 200
    k1 = c.post(f"/api/portal/docs/{did}/share", headers=alpha_admin).json()["key"]
    k2 = c.post(f"/api/portal-docs/{did}/share", headers=admin).json()["key"]
    info = get(k1, "").json()
    assert info["title"] == "COI" and info["company"] == "Portal Alpha" and "id" not in info
    r = get(k2)
    assert r.content == PDF and r.headers["content-disposition"].startswith("attachment")
    assert get("nonsense").status_code == 410

    def shown():
        return next(d for d in c.get(f"/api/portal/companies/{a}/home", headers=alpha_admin).json()["folder"] if d["id"] == did)["shared_until"]

    assert shown()
    assert c.delete(f"/api/portal/docs/{did}/share", headers=alpha_admin).status_code == 200  # every link, whoever made it
    assert get(k1).status_code == get(k2).status_code == 410 and shown() is None
    key = c.post(f"/api/portal/docs/{did}/share", headers=alpha_admin).json()["key"]
    from app.core.db import db_session

    with db_session(platform_admin=True) as db:
        db.execute(text("UPDATE portal_shares SET expires_at = now() - interval '1 minute' WHERE doc_id = :d"), {"d": did})
    assert get(key).status_code == 410 and shown() is None
    key = c.post(f"/api/portal/docs/{did}/share", headers=alpha_admin).json()["key"]
    assert c.delete(f"/api/portal-docs/{did}", headers=admin).status_code == 200
    assert get(key).status_code == 410
    rid = _ask(c, admin, a, title="Not for sharing")
    c.post(f"/api/portal/requests/{rid}/files", headers=alpha_admin, files={"files": ("x.pdf", PDF)})
    sent = next(r for r in c.get(f"/api/portal/companies/{a}/home", headers=alpha_admin).json()["requests"] if r["id"] == rid)["files"][0]["id"]
    assert c.post(f"/api/portal/docs/{sent}/share", headers=alpha_admin).status_code == 400


def test_files_are_encrypted_on_disk(c, admin, two):
    did = _doc(c, admin, two[0]).json()["id"]
    import os

    with create_engine(os.environ["MA_DATABASE_ADMIN_URL"]).begin() as conn:
        conn.execute(text("SELECT set_config('app.platform_admin', 'on', true)"))
        key = conn.execute(text("SELECT storage_key FROM portal_docs WHERE id = :i"), {"i": did}).scalar()
    from app.core.storage import storage

    assert b"balance sheet" not in storage.path(key).read_bytes()
    assert files.send("coi.pdf", key).body == PDF
    assert c.delete(f"/api/portal-docs/{did}", headers=admin).status_code == 200
    assert not storage.path(key).exists()


def test_wrong_passwords_lock_the_login(c, admin, two):
    out = _add(c, admin, two[0], "lock@alpha.example.com", "staff")
    _join(c, out["invite_key"])
    good = {"email": "lock@alpha.example.com", "password": PW}
    for _ in range(MAX_FAILED):
        assert c.post("/api/auth/login", json={**good, "password": "nope"}).status_code == 401
    assert c.post("/api/auth/login", json=good).status_code == 429
    key = c.post(f"/api/clients/{two[0]}/portal/users/{out['id']}/reset", headers=admin).json()["invite_key"]
    _join(c, key)
    assert "token" in c.post("/api/auth/login", json=good).json()


def test_turning_off_resetting_and_removing_take_effect_at_once(c, admin, two):
    a, b = two
    out = _add(c, admin, a, "both@alpha.example.com", "staff")
    h, _ = _join(c, out["invite_key"])
    again = _add(c, admin, b, "both@alpha.example.com", "staff")
    assert again == {"id": out["id"], "invite_key": None}  # one login, two companies
    assert len(c.get("/api/portal/me", headers=h).json()["companies"]) == 2
    c.delete(f"/api/clients/{b}/portal/users/{out['id']}", headers=admin)
    assert c.get(f"/api/portal/companies/{b}/home", headers=h).status_code == 404
    u = f"/api/clients/{a}/portal/users/{out['id']}"
    c.patch(u, headers=admin, json={"is_active": False})
    assert c.get("/api/portal/me", headers=h).status_code == 401
    assert c.post("/api/auth/login", json={"email": "both@alpha.example.com", "password": PW}).status_code == 401
    c.patch(u, headers=admin, json={"is_active": True})
    assert c.get("/api/portal/me", headers=h).status_code == 401  # the old session doesn't come back
    c.patch(u, headers=admin, json={"level": "admin"})
    h = _h(c.post("/api/auth/login", json={"email": "both@alpha.example.com", "password": PW}).json()["token"])
    assert c.get(f"/api/portal/companies/{a}/home", headers=h).status_code == 403  # now an admin: authenticator first


def test_who_in_the_firm_may_do_what(c, admin, staff, two):
    a = two[0]
    body = {"name": "X", "email": "x@alpha.example.com", "level": "staff"}
    assert c.post(f"/api/clients/{a}/portal/users", headers=staff, json=body).status_code == 403
    assert c.get(f"/api/clients/{a}/portal", headers=staff).status_code == 403  # no access to this client
    assert _doc(c, staff, a).status_code == 403
    assert c.get("/api/portal-banners", headers=staff).status_code == 403
    assert c.post(f"/api/clients/{a}/portal/users", headers=admin, json={**body, "email": "staff@sreshta.local"}).status_code in (409, 422)
    r = c.post("/api/admin/users", headers=admin, json={"name": "Z", "email": "owner@alpha.example.com", "password": "Something-1234", "role": "member"})
    assert r.status_code in (400, 409)


def _png():
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (8, 4), "purple").save(b, "PNG")
    return b.getvalue()


def test_banners_reach_the_right_clients(c, admin, two, alpha_admin, beta_admin):
    a, b = two

    def add(title, image=None, **kw):
        return c.post("/api/portal-banners", headers=admin, data={"title": title, **kw}, files={"image": ("b.png", image)} if image else None)

    every, only_b = add("For all", _png()).json(), add("Only Beta", client_ids=[b]).json()
    add("Over", ends_on="2020-01-01")
    add("Not yet", starts_on="2099-01-01")
    assert add("Bad link", link_url="javascript:alert(1)").status_code == 400
    assert add("Bad link", link_url="http://example.com").status_code == 400
    assert add("Bad picture", b"<svg onload=alert(1)>").status_code == 400

    def seen(h, cid):
        return [x["title"] for x in c.get(f"/api/portal/companies/{cid}/home", headers=h).json()["banners"]]

    assert seen(alpha_admin, a) == ["For all"] and seen(beta_admin, b) == ["For all", "Only Beta"]
    r = c.get(f"/api/portal/companies/{a}/banners/{every['id']}/image", headers=alpha_admin)
    assert r.headers["content-type"] == "image/png"
    assert c.get(f"/api/portal/companies/{a}/banners/{only_b['id']}/image", headers=alpha_admin).status_code == 404
    c.patch(f"/api/portal-banners/{every['id']}", headers=admin, json={"is_active": False})
    assert seen(alpha_admin, a) == []


def test_picture_banners_need_no_title_and_can_be_put_in_order(c, admin):
    def add(name, **kw):
        return c.post("/api/portal-banners", headers=admin, data=kw, files={"image": (name, _png())}).json()

    def order():
        return [x["id"] for x in c.get("/api/portal-banners", headers=admin).json() if x["id"] in (one["id"], two_["id"], three["id"])]

    one, two_, three = add("Diwali offer.png"), add("GST camp.png"), add("x.png", title="Named")
    assert (one["title"], one["shape"], three["title"]) == ("Diwali offer", 2.0, "Named")
    assert c.post("/api/portal-banners", headers=admin, data={"text": "no title, no picture"}).status_code == 400
    c.patch(f"/api/portal-banners/{three['id']}", headers=admin, json={"move": "up"})
    assert order() == [one["id"], three["id"], two_["id"]]
    c.patch(f"/api/portal-banners/{two_['id']}", headers=admin, json={"move": "down"})  # last already
    assert order() == [one["id"], three["id"], two_["id"]]
    assert all(x["is_active"] for x in c.get("/api/portal-banners", headers=admin).json() if x["id"] in order())
    for x in (one, two_, three):
        c.delete(f"/api/portal-banners/{x['id']}", headers=admin)


def test_another_firm_sees_nothing(two, alpha_admin):
    """Row-level security: with another firm's scope the database itself hides every portal row."""
    from app.core.db import db_session

    with db_session(firm_id=999999) as db:
        for t in ("portal_users", "portal_access", "portal_requests", "portal_docs", "portal_banners", "portal_shares", "client_contacts", "mailboxes",
                  "inbound_items", "inbound_files", "wa_accounts", "wa_messages", "client_tasks", "client_task_files"):
            assert db.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0, t


def test_everything_is_on_the_audit_trail_and_goes_with_the_client(c, admin, two, beta_admin):
    b = two[1]
    acts = {e["action"] for e in c.get(f"/api/audit?client_id={b}&limit=500", headers=admin).json()["events"]}
    assert {"portal_user.add", "portal_doc.add", "portal.file_downloaded"} <= acts
    r = c.post(f"/api/admin/clients/{b}/delete", headers=admin, json={"confirm_name": "Portal Beta"})
    assert r.status_code == 200, r.text
    assert c.get("/api/portal/me", headers=beta_admin).json()["companies"] == []
