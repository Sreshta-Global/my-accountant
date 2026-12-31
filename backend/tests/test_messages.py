"""Messages among staff: who can see what, and that nothing leaks out of a conversation."""

import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.storage import storage
from app.main import app
from app.portal import chat as api
from tests.test_portal import PDF, _staff

PW = "ChangeMe-2026!"
PERMS = [f"{m}:{a}" for m in ("reco", "bills", "sales") for a in ("view", "prepare")]


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def w(c):
    """Two clients; Priya, Ravi and Suresh work on the first, Asha on neither."""
    admin = _staff(c, "admin@sreshta.local")
    x = {"admin": admin, "ids": {}}
    x["one"], x["two"] = (c.post("/api/admin/clients", headers=admin, json={"name": n}).json()["id"] for n in ("Chat One", "Chat Two"))
    for n in ("priya", "ravi", "suresh", "asha"):
        i = c.post("/api/admin/users", headers=admin, json={"name": n.title(), "email": f"{n}@chat.test", "password": PW}).json()["id"]
        x["ids"][n], x[n] = i, _staff(c, f"{n}@chat.test")
        if n != "asha":
            assert c.put(f"/api/admin/users/{i}/grants", headers=admin, json={"client_id": x["one"], "permissions": PERMS}).status_code == 200
    x["ids"]["admin"] = c.get("/api/auth/me", headers=admin).json()["user"]["id"]
    return x


def _make(c, w, who, people, **kw):
    r = c.post("/api/messages/chats", headers=w[who], json={"user_ids": [w["ids"][p] for p in people], **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _say(c, w, who, g, body="", files=(), **data):
    return c.post(f"/api/messages/chats/{g}/messages", headers=w[who], data={"body": body, **data}, files=[("files", f) for f in files] or None)


def _read(c, w, who, g, **params):
    return c.get(f"/api/messages/chats/{g}/messages", headers=w[who], params=params)


def _bodies(c, w, who, g):
    return [m["body"] for m in _read(c, w, who, g).json()["messages"] if not m["note"]]


def _names(c, w, who):
    return {x["name"] for x in c.get("/api/messages/chats", headers=w[who]).json()}


def test_one_to_one_is_private_and_made_once(c, w):
    g = _make(c, w, "priya", ["asha"], direct=True)
    assert _make(c, w, "asha", ["priya"], direct=True) == g
    m = _say(c, w, "priya", g, "Between us").json()["id"]
    assert _bodies(c, w, "asha", g) == ["Between us"]
    assert "Priya" in _names(c, w, "asha")
    for other in ("ravi", "admin"):  # a firm admin gets no more than anyone else
        assert _read(c, w, other, g).status_code == 404
        assert _say(c, w, other, g, "hello").status_code == 404
        assert c.get(f"/api/messages/chats/{g}", headers=w[other]).status_code == 404
        assert c.get("/api/messages/search", headers=w[other], params={"q": "Between"}).json()["hits"] == []
        assert c.patch(f"/api/messages/chats/{g}/messages/{m}", headers=w[other], json={"body": "x"}).status_code == 404
    assert c.post(f"/api/messages/chats/{g}/members", headers=w["priya"], json={"user_ids": [w["ids"]["ravi"]]}).status_code == 403


def test_a_clients_group_needs_access_to_the_client(c, w):
    no = c.post("/api/messages/chats", headers=w["priya"], json={"user_ids": [w["ids"]["asha"]], "name": "X", "client_id": w["one"]})
    assert no.status_code == 400 and "Asha" in no.json()["detail"]
    assert c.post("/api/messages/chats", headers=w["asha"], json={"user_ids": [w["ids"]["priya"]], "name": "X", "client_id": w["one"]}).status_code == 403
    assert [p["name"] for p in c.get("/api/messages/people", headers=w["priya"], params={"client_id": w["one"]}).json() if p["name"] == "Asha"] == []
    g = _make(c, w, "priya", ["ravi"], name="GST", client_id=w["one"])
    assert _say(c, w, "ravi", g, "Return is ready").status_code == 200
    # access taken away: the group closes at once, for reading, writing and searching
    grants = f"/api/admin/users/{w['ids']['ravi']}/grants"
    c.put(grants, headers=w["admin"], json={"client_id": w["one"], "permissions": []})
    assert _read(c, w, "ravi", g).status_code == 404 and _say(c, w, "ravi", g, "x").status_code == 404
    assert c.get("/api/messages/search", headers=w["ravi"], params={"q": "ready"}).json()["hits"] == []
    assert next(m for m in c.get(f"/api/messages/chats/{g}", headers=w["priya"]).json()["members"] if m["name"] == "Ravi")["off"]
    c.put(grants, headers=w["admin"], json={"client_id": w["one"], "permissions": PERMS})
    assert _read(c, w, "ravi", g).status_code == 200


def test_the_reporting_partner_opens_every_group_of_the_client(c, w):
    g = _make(c, w, "priya", ["ravi"], name="Audit", client_id=w["one"])
    s = _make(c, w, "priya", ["ravi"], name="Lunch")
    _say(c, w, "priya", g, "Stock is not tied")
    assert _read(c, w, "suresh", g).status_code == 404
    bad = c.put(f"/api/admin/clients/{w['one']}/partner", headers=w["admin"], json={"user_id": w["ids"]["asha"]})
    assert bad.status_code == 400
    assert c.put(f"/api/admin/clients/{w['one']}/partner", headers=w["priya"], json={"user_id": w["ids"]["priya"]}).status_code == 403
    assert c.put(f"/api/admin/clients/{w['one']}/partner", headers=w["admin"], json={"user_id": w["ids"]["suresh"]}).status_code == 200
    assert _bodies(c, w, "suresh", g) == ["Stock is not tied"]
    row = next(x for x in c.get("/api/messages/chats", headers=w["suresh"]).json() if x["id"] == g)
    assert not row["joined"] and row["unread"] == 0
    assert _say(c, w, "suresh", g, "x").status_code == 403  # joins first, so that the others know
    assert c.post(f"/api/messages/chats/{g}/join", headers=w["suresh"]).status_code == 200
    assert _say(c, w, "suresh", g, "Please fix today").status_code == 200
    assert any(m["note"] and "Suresh joined" in m["body"] for m in _read(c, w, "ravi", g).json()["messages"])
    assert _read(c, w, "suresh", s).status_code == 404  # not a group of the client
    c.put(f"/api/admin/clients/{w['one']}/partner", headers=w["admin"], json={"user_id": None})


def test_joining_later_and_leaving(c, w):
    g = _make(c, w, "priya", ["ravi"], name="Team")
    _say(c, w, "priya", g, "Before Asha")
    assert c.post(f"/api/messages/chats/{g}/members", headers=w["ravi"], json={"user_ids": [w["ids"]["asha"]]}).status_code == 403
    assert c.post(f"/api/messages/chats/{g}/members", headers=w["priya"], json={"user_ids": [w["ids"]["asha"]]}).json() == {"added": 1}
    old = _read(c, w, "priya", g).json()["messages"][1]["id"]
    _say(c, w, "ravi", g, "After Asha", reply_to=old)
    assert _bodies(c, w, "asha", g) == ["After Asha"]
    seen = _read(c, w, "asha", g).json()["messages"]
    assert all(m["reply"] is None for m in seen)  # nor what an old message said, through a reply to it
    assert _bodies(c, w, "asha", g) == [m["body"] for m in _read(c, w, "asha", g, start=1).json()["messages"] if not m["note"]]
    assert c.get("/api/messages/search", headers=w["asha"], params={"q": "Before"}).json()["hits"] == []
    assert _say(c, w, "asha", g, "x", reply_to=old).status_code == 404
    c.delete(f"/api/messages/chats/{g}/members/{w['ids']['asha']}", headers=w["priya"])
    assert _read(c, w, "asha", g).status_code == 404 and "Team" not in _names(c, w, "asha")
    c.post(f"/api/messages/chats/{g}/members", headers=w["priya"], json={"user_ids": [w["ids"]["asha"]], "show_old": True})
    assert _bodies(c, w, "asha", g) == ["Before Asha", "After Asha"]
    # the maker leaves: the rest can still run the group
    assert c.delete(f"/api/messages/chats/{g}/members/{w['ids']['priya']}", headers=w["priya"]).status_code == 200
    assert c.patch(f"/api/messages/chats/{g}", headers=w["ravi"], json={"name": "Team 2"}).status_code == 200


def test_unread_read_and_mentions(c, w):
    g = _make(c, w, "priya", ["ravi", "asha"], name="Unread")
    start = c.get("/api/messages/unread", headers=w["ravi"]).json()["count"]
    m = _say(c, w, "priya", g, "@Ravi please check", mentions=[w["ids"]["ravi"], w["ids"]["suresh"]]).json()["id"]
    assert c.get("/api/messages/unread", headers=w["ravi"]).json()["count"] == start + 1
    got = _read(c, w, "ravi", g).json()
    assert got["messages"][-1]["mentions"] == [w["ids"]["ravi"]]  # only people in the group
    c.post(f"/api/messages/chats/{g}/read", headers=w["ravi"], json={"last_id": m + 1000})
    assert c.get("/api/messages/unread", headers=w["ravi"]).json()["count"] == start
    assert _read(c, w, "priya", g).json()["read"][str(w["ids"]["ravi"])] == m
    _say(c, w, "priya", g, "Again")  # a number from the future doesn't hide what comes next
    assert c.get("/api/messages/unread", headers=w["ravi"]).json()["count"] == start + 1


def test_correcting_and_deleting(c, w, monkeypatch):
    g = _make(c, w, "priya", ["ravi", "admin"], name="Fixes")
    m = _say(c, w, "priya", g, "ITC is 14,200").json()["id"]
    url = f"/api/messages/chats/{g}/messages/{m}"
    assert c.patch(url, headers=w["ravi"], json={"body": "x"}).status_code == 403
    assert c.patch(url, headers=w["priya"], json={"body": "ITC is 12,400"}).status_code == 200
    assert c.post(url + "/pin", headers=w["ravi"], json={"on": True}).status_code == 200
    assert c.get(f"/api/messages/chats/{g}", headers=w["priya"]).json()["pins"][0]["text"] == "ITC is 12,400"
    last = lambda who: _read(c, w, who, g).json()["messages"][-1]  # noqa: E731
    assert last("ravi")["edited"] and last("ravi")["was"] is None and last("admin")["was"] == "ITC is 14,200"
    monkeypatch.setattr(api, "EDIT_FOR", timedelta(0))
    assert c.patch(url, headers=w["priya"], json={"body": "late"}).status_code == 409
    assert c.delete(url, headers=w["ravi"]).status_code == 403
    assert c.delete(url, headers=w["priya"]).status_code == 200
    assert last("ravi")["deleted"] and last("ravi")["body"] == "" and last("ravi")["was"] is None
    assert last("admin")["was"] == "ITC is 14,200"
    assert c.get(f"/api/messages/chats/{g}", headers=w["priya"]).json()["pins"] == []
    assert c.get("/api/messages/search", headers=w["ravi"], params={"q": "12,400"}).json()["hits"] == []


def test_files_are_kept_once_and_open_only_to_the_group(c, w):
    g = _make(c, w, "priya", ["ravi"], name="Files", client_id=w["one"])
    other = _make(c, w, "priya", ["asha"], name="Other")
    m = _say(c, w, "priya", g, files=[("GSTR-2B Nov.pdf", PDF)]).json()["id"]
    f = _read(c, w, "ravi", g).json()["messages"][-1]["files"][0]
    assert c.get(f"/api/messages/files/{f['id']}", headers=w["ravi"]).content == PDF
    assert c.get(f"/api/messages/files/{f['id']}", headers=w["asha"]).status_code == 404
    _say(c, w, "priya", other, "same", files=[("again.pdf", PDF)])
    with create_engine(os.environ["MA_DATABASE_ADMIN_URL"]).begin() as db:
        db.execute(text("select set_config('app.platform_admin', 'on', true)"))
        keys = list(db.scalars(text("select storage_key from chat_files where group_id in (:a, :b)"), {"a": g, "b": other}))
    assert len(set(keys)) == 2 and len({os.stat(storage.path(k)).st_ino for k in keys}) == 1  # two names, one file on disk
    assert _say(c, w, "priya", g, files=[("x.exe", b"MZ")]).status_code == 400
    assert _say(c, w, "priya", g).status_code == 400
    # into Master Documents, once, and from there into another message
    save = {"to": "master", "category": "GST", "title": "2B November"}
    assert c.post(f"/api/messages/files/{f['id']}/save", headers=w["ravi"], json=save).status_code == 200
    assert c.post(f"/api/messages/files/{f['id']}/save", headers=w["ravi"], json=save).status_code == 409
    d = next(d for d in c.get(f"/api/clients/{w['one']}/portal", headers=w["priya"]).json()["folder"] if d["title"] == "2B November")
    assert d["admin_only"] and c.get(f"/api/portal-docs/{d['id']}/file", headers=w["priya"]).content == PDF
    picks = c.get(f"/api/messages/chats/{g}/client-files", headers=w["priya"], params={"q": "2b nov"}).json()
    assert [p["id"] for p in picks] == [d["id"]]
    assert _say(c, w, "priya", g, "From the folder", doc_ids=[d["id"]]).status_code == 200
    assert _say(c, w, "priya", other, "Wrong place", doc_ids=[d["id"]]).status_code == 404
    c.delete(f"/api/messages/chats/{g}/messages/{m}", headers=w["priya"])
    assert c.get(f"/api/messages/files/{f['id']}", headers=w["ravi"]).status_code == 404


def test_search(c, w):
    g = _make(c, w, "priya", ["ravi"], name="Find me", client_id=w["one"])
    _say(c, w, "priya", g, "Zebra invoice 100% checked", files=[("Purchase_register.pdf", PDF)])
    _say(c, w, "ravi", g, "Zebra only")

    def find(who="ravi", **p):
        return [h["text"] for h in c.get("/api/messages/search", headers=w[who], params=p).json()["hits"]]

    assert find(q="zebra") == ["Zebra only", "Zebra invoice 100% checked"]
    assert find(q="invoice zebra") == ["Zebra invoice 100% checked"]
    assert find(q="zebra purchase_register") == find(q="100%", group_id=g) == ["Zebra invoice 100% checked"]
    assert find(q="zebra", only="files") == [] and find(q="purchase", only="files", group_id=g) == ["Zebra invoice 100% checked"]
    assert find(q="zebra", user_id=w["ids"]["ravi"]) == ["Zebra only"]
    assert find(q="zebra", client_id=w["two"]) == [] and find(q="") == [] and find("asha", q="zebra") == []
    assert find(q="zebra", since="2099-01-01T00:00:00Z") == []


def test_paging(c, w, monkeypatch):
    monkeypatch.setattr(api, "PAGE", 3)
    monkeypatch.setattr(api, "WINDOW", 5)
    g = _make(c, w, "priya", ["ravi"], name="Long")
    for i in range(8):
        _say(c, w, "priya", g, f"m{i}")
    a = _read(c, w, "ravi", g).json()
    assert [m["body"] for m in a["messages"]] == ["m5", "m6", "m7"] and not a["newer"]
    b = _read(c, w, "ravi", g, start=a["older"]).json()
    assert [m["body"] for m in b["messages"]] == ["m2", "m3", "m4", "m5", "m6"] and b["newer"]


def test_a_deleted_client_takes_its_groups_along(c, w):
    cid = c.post("/api/admin/clients", headers=w["admin"], json={"name": "Chat Gone"}).json()["id"]
    c.put(f"/api/admin/users/{w['ids']['priya']}/grants", headers=w["admin"], json={"client_id": cid, "permissions": PERMS})
    g = _make(c, w, "admin", ["priya"], name="Goes too", client_id=cid)
    first = _say(c, w, "admin", g, "hi", files=[("a.pdf", PDF)]).json()["id"]
    _say(c, w, "priya", g, "reply", reply_to=first)
    r = c.post(f"/api/admin/clients/{cid}/delete", headers=w["admin"], json={"confirm_name": "Chat Gone"})
    assert r.status_code == 200, r.text
    assert "Goes too" not in _names(c, w, "admin")


def test_sending_never_holds_up_the_other_requests(c, w):
    """An async route that waits for a row stops every other request, also the one that has the row."""
    import inspect

    from app.api import messages, portal_messages

    assert not inspect.iscoroutinefunction(messages.send) and not inspect.iscoroutinefunction(portal_messages.send)
