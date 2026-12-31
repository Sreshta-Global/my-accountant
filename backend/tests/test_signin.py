"""One login for both apps: the tracker's ticked people, and the way in from the tracker."""

import base64
import hashlib

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.main import app
from test_portal import _h, _staff

SECRET = "the-browsers-own-secret-0123456789"
OWN = "Something-1234"


def challenge(secret=SECRET):
    return base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()).decode().rstrip("=")


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def w(c):
    admin = _staff(c, "admin@sreshta.local")
    firm = c.get("/api/auth/me", headers=admin).json()["firm"]
    assert c.patch("/api/admin/firm", headers=admin, json={"tracker_url": "https://tracker.example.com"}).status_code == 200
    key = _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])
    yield {"admin": admin, "key": key, "slug": firm["slug"]}
    c.put("/api/tracker/people", headers=key, json={"people": []})
    c.patch("/api/admin/firm", headers=admin, json={"tracker_url": firm["tracker_url"] or ""})


def p(n, name, **kw):
    return {"id": n, "name": name.title(), "email": f"{name}@signin.test", "is_active": True, **kw}


def tick(c, w, *people):
    r = c.put("/api/tracker/people", headers=w["key"], json={"people": list(people)})
    assert r.status_code == 200, r.text
    return {int(k): v for k, v in r.json()["people"].items()}


def ask(c, w, n, secret=SECRET):
    return c.post("/api/tracker/sign-in", headers=w["key"], json={"id": n, "challenge": challenge(secret)})


def finish(c, code, secret=SECRET, **kw):
    return c.post("/api/auth/tracker", json={"code": code, "secret": secret, **kw})


def enter(c, w, n):
    return finish(c, ask(c, w, n).json()["code"])


def user(c, w, email):
    return next((u for u in c.get("/api/admin/users", headers=w["admin"]).json() if u["email"] == email), None)


def flag(c, w):
    return c.get(f"/api/branding?firm={w['slug']}").json()["tracker_login"]


def test_a_ticked_person_gets_a_login_and_comes_in(c, w):
    assert flag(c, w) is None
    assert tick(c, w, p(1, "ravi")) == {1: "ready"}
    u = user(c, w, "ravi@signin.test")
    assert (u["role"], u["is_active"], u["grants"], u["tracker_login"]) == ("member", True, [], True)
    assert flag(c, w) == "https://tracker.example.com"
    r = enter(c, w, 1)
    me = c.get("/api/auth/me", headers=_h(r.json()["token"])).json()
    assert me["user"]["email"] == "ravi@signin.test" and me["clients"] == []
    assert tick(c, w, p(1, "ravi")) == {1: "ready"} and user(c, w, "ravi@signin.test")["id"] == u["id"]
    for pw in ("", "!", "anything"):
        assert c.post("/api/auth/login", json={"email": "ravi@signin.test", "password": pw}).status_code == 401


def test_the_code_is_for_one_browser_once_and_not_for_long(c, w):
    tick(c, w, p(1, "ravi"))
    code = ask(c, w, 1).json()["code"]
    assert finish(c, code, "another-browser").status_code == 401
    assert finish(c, code).status_code == 401                 # a wrong try ends it
    code = ask(c, w, 1).json()["code"]
    assert finish(c, code).status_code == 200 and finish(c, code).status_code == 401
    code = ask(c, w, 1).json()["code"]
    with create_engine(get_settings().database_url).begin() as db:
        db.execute(text("select set_config('app.platform_admin', 'on', true)"))
        db.execute(text("update tracker_signins set expires_at = now() - interval '1 second'"))
    assert finish(c, code).status_code == 401
    assert finish(c, "made-up").status_code == 401
    assert c.post("/api/tracker/sign-in", json={"id": 1, "challenge": challenge()}).status_code == 401
    assert ask(c, w, 999).status_code == 404


def test_unticked_or_deactivated_is_closed_at_once(c, w):
    tick(c, w, p(1, "ravi"), p(2, "asha"))
    inside = _h(enter(c, w, 1).json()["token"])
    code = ask(c, w, 1).json()["code"]
    assert tick(c, w, p(1, "ravi", is_active=False), p(2, "asha")) == {1: "off", 2: "ready"}
    assert c.get("/api/auth/me", headers=inside).status_code == 401 and finish(c, code).status_code == 401 and ask(c, w, 1).status_code == 404
    assert tick(c, w, p(1, "ravi"), p(2, "asha"))[1] == "ready" and enter(c, w, 1).status_code == 200
    tick(c, w, p(2, "asha"))
    assert not user(c, w, "ravi@signin.test")["is_active"]
    # the access list says active, but the tick rules this app
    c.put("/api/tracker/access", headers=w["key"], json={"people": [{"email": "ravi@signin.test", "super_admin": False, "is_active": True, "clients": {}}], "pans": []})
    assert not user(c, w, "ravi@signin.test")["is_active"]
    c.delete("/api/tracker/access", headers=w["key"])
    assert tick(c, w, p(1, "ravi"), p(2, "asha"))[1] == "ready"


def test_someone_who_had_a_password_here(c, w):
    uid = c.post("/api/admin/users", headers=w["admin"], json={"name": "Old", "email": "old@signin.test", "password": OWN}).json()["id"]
    login = {"email": "old@signin.test", "password": OWN}
    assert c.post("/api/auth/login", json=login).status_code == 200
    tick(c, w, p(5, "old"))
    r = c.post("/api/auth/login", json=login)
    assert r.status_code == 403 and "Sign in with Work Tracker" in r.json()["detail"]
    assert user(c, w, "old@signin.test")["id"] == uid and enter(c, w, 5).status_code == 200
    assert c.patch(f"/api/admin/users/{uid}", headers=w["admin"], json={"is_active": False}).status_code == 409
    assert c.patch(f"/api/admin/users/{uid}", headers=w["admin"], json={"password": OWN}).status_code == 409
    assert c.delete(f"/api/admin/users/{uid}", headers=w["admin"]).status_code == 409
    tick(c, w)
    assert c.post("/api/auth/login", json=login).status_code == 401
    assert c.patch(f"/api/admin/users/{uid}", headers=w["admin"], json={"is_active": True}).status_code == 200
    assert c.post("/api/auth/login", json=login).status_code == 200


def test_a_firm_admin_keeps_the_password(c, w):
    tick(c, w, {"id": 9, "name": "Boss", "email": "admin@sreshta.local", "is_active": True})
    assert enter(c, w, 9).status_code == 200 and _staff(c, "admin@sreshta.local")
    tick(c, w)
    assert _staff(c, "admin@sreshta.local") and user(c, w, "admin@sreshta.local")["is_active"] and ask(c, w, 9).status_code == 404


def test_a_new_email_is_the_same_person(c, w):
    tick(c, w, p(1, "ravi"))
    uid = user(c, w, "ravi@signin.test")["id"]
    tick(c, w, {**p(1, "ravi"), "email": "Ravi.K@signin.test"})
    assert user(c, w, "ravi.k@signin.test")["id"] == uid and user(c, w, "ravi@signin.test") is None
    assert tick(c, w, {**p(1, "ravi"), "email": "ravi.k@signin.test"}, {**p(3, "x"), "email": "ravi.k@signin.test"}) == {1: "ready", 3: "taken"}
    tick(c, w, p(1, "ravi"))
    # deleted and added again in the tracker: another number, the same email
    assert tick(c, w, p(31, "ravi")) == {31: "ready"} and user(c, w, "ravi@signin.test")["id"] == uid


def test_a_clients_email_is_never_made_staff(c, w):
    co = c.post("/api/admin/clients", headers=w["admin"], json={"name": "Signin Client"}).json()["id"]
    r = c.post(f"/api/clients/{co}/portal/users", headers=w["admin"], json={"name": "Cl", "email": "client@signin-test.com", "level": "admin"})
    assert r.status_code == 200, r.text
    assert tick(c, w, {**p(7, "client"), "email": "client@signin-test.com"}) == {7: "client"} and user(c, w, "client@signin-test.com") is None


def test_the_authenticator_is_still_asked(c, w):
    tick(c, w, p(8, "totp"))
    h, secret = _h(enter(c, w, 8).json()["token"]), pyotp.random_base32()
    assert c.post("/api/auth/mfa/enable", headers=h, json={"secret": secret, "code": pyotp.TOTP(secret).now()}).status_code == 200
    code = ask(c, w, 8).json()["code"]
    assert finish(c, code).json() == {"mfa_required": True}
    assert finish(c, code, totp="000000").status_code == 401
    assert "token" in finish(c, code, totp=pyotp.TOTP(secret).now()).json()
    code = ask(c, w, 8).json()["code"]
    assert [finish(c, code, totp="000000").json()["detail"][:3] for _ in range(6)] == ["The"] * 5 + ["Thi"]
    assert finish(c, code, totp=pyotp.TOTP(secret).now()).status_code == 401


def test_nothing_without_a_live_key(c, w):
    tick(c, w, p(1, "ravi"))
    code = ask(c, w, 1).json()["code"]
    c.delete("/api/admin/tracker/key", headers=w["admin"])
    assert finish(c, code).status_code == 401 and flag(c, w) is None
    w["key"].update(_h(c.post("/api/admin/tracker/key", headers=w["admin"]).json()["key"]))
    assert enter(c, w, 1).status_code == 200
