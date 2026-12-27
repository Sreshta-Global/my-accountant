"""Groups with a client's own people: what each side sees, and that nothing else of the firm's is reachable."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.test_messages import PERMS, PW
from tests.test_portal import PDF, _add, _doc, _join, _staff


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def w(c):
    admin = _staff(c, "admin@sreshta.local")
    x = {"admin": admin, "ids": {"admin": c.get("/api/auth/me", headers=admin).json()["user"]["id"]}}
    x["one"], x["two"] = (c.post("/api/admin/clients", headers=admin, json={"name": n}).json()["id"] for n in ("Group One", "Group Two"))
    for n in ("meera", "karan", "dev"):  # dev has no access to the client
        i = c.post("/api/admin/users", headers=admin, json={"name": n.title(), "email": f"{n}@group.test", "password": PW}).json()["id"]
        x["ids"][n], x[n] = i, _staff(c, f"{n}@group.test")
        if n != "dev":
            c.put(f"/api/admin/users/{i}/grants", headers=admin, json={"client_id": x["one"], "permissions": PERMS})
    for n, cid, lv in (("owner", "one", "admin"), ("clerk", "one", "staff"), ("other", "two", "staff")):
        r = _add(c, admin, x[cid], f"{n}@client.example.com", lv)
        x["ids"][n], x[n] = -r["id"], _join(c, r["invite_key"], mfa=lv == "admin")[0]
    return x


def _make(c, w, who, people, code=200, **kw):
    r = c.post("/api/messages/chats", headers=w[who], json={"user_ids": [w["ids"][p] for p in people], "name": "GST", "client_id": w["one"], "with_client": True, **kw})
    assert r.status_code == code, r.text
    return r.json().get("id")


def _root(who):
    return "/api/portal" if who in ("owner", "clerk", "other") else "/api/messages"


def _say(c, w, who, g, body="", files=(), **data):
    return c.post(f"{_root(who)}/chats/{g}/messages", headers=w[who], data={"body": body, **data}, files=[("files", f) for f in files] or None)


def _read(c, w, who, g, **params):
    return c.get(f"{_root(who)}/chats/{g}/messages", headers=w[who], params=params)


def _bodies(c, w, who, g):
    return [m["body"] for m in _read(c, w, who, g).json()["messages"] if not m["note"]]


def _chats(c, w, who, cid="one"):
    return c.get(f"/api/portal/companies/{w[cid]}/chats", headers=w[who])


def test_both_sides_talk(c, w):
    g = _make(c, w, "meera", ["owner", "clerk", "karan"])
    assert _say(c, w, "meera", g, "Please send the sales register").status_code == 200
    row = next(x for x in _chats(c, w, "owner").json() if x["id"] == g)
    assert row["unread"] == 1 and row["last"]["by"] == "Meera" and {p["name"] for p in row["people"]} == {"Meera", "Karan", "A person"}
    before = c.get("/api/messages/unread", headers=w["karan"]).json()["count"]
    m = _say(c, w, "owner", g, "Attached", files=[("register.pdf", PDF)]).json()["id"]
    assert c.get("/api/messages/unread", headers=w["karan"]).json()["count"] == before + 1
    last = _read(c, w, "karan", g).json()["messages"][-1]
    assert last["user"]["client"] and last["user"]["id"] == w["ids"]["owner"] and not last["mine"]
    assert c.get(f"/api/messages/files/{last['files'][0]['id']}", headers=w["karan"]).content == PDF
    seen = _read(c, w, "clerk", g).json()
    assert [x["body"] for x in seen["messages"] if not x["note"]] == ["Please send the sales register", "Attached"]
    assert c.get(f"/api/portal/chat-files/{seen['messages'][-1]['files'][0]['id']}", headers=w["clerk"]).content == PDF
    # what is the firm's own matter isn't told
    assert not {"was", "pinned"} & set(seen["messages"][0]) and "read" not in seen and "saved_to" not in seen["messages"][-1]["files"][0]
    c.post(f"/api/portal/chats/{g}/read", headers=w["clerk"], json={"last_id": m})
    assert next(x for x in _chats(c, w, "clerk").json() if x["id"] == g)["unread"] == 0
    assert _read(c, w, "meera", g).json()["read"][str(w["ids"]["clerk"])] == m
    assert _say(c, w, "karan", g, "Thank you", reply_to=m, mentions=[w["ids"]["owner"]]).status_code == 200
    got = _read(c, w, "owner", g).json()["messages"][-1]
    assert got["reply"]["text"] == "Attached" and got["mentions"] == [w["ids"]["owner"]]
    row = next(x for x in c.get("/api/messages/chats", headers=w["meera"]).json() if x["id"] == g)
    assert row["kind"] == "shared"
    hits = c.get("/api/messages/search", headers=w["meera"], params={"q": "attached", "user_id": w["ids"]["owner"]}).json()["hits"]
    assert [h["text"] for h in hits] == ["Attached"] and hits[0]["by"]["client"]


def test_who_can_be_in_one(c, w):
    _make(c, w, "meera", ["karan"], 400)  # nobody from the client
    _make(c, w, "meera", ["owner"], 400, client_id=None)
    _make(c, w, "meera", ["other"], 400)  # another client's person
    _make(c, w, "meera", ["owner", "dev"], 400)
    _make(c, w, "dev", ["owner"], 403)
    _make(c, w, "meera", ["owner"], 400, with_client=False)  # an internal group can never hold a client
    _make(c, w, "meera", ["owner"], 400, with_client=False, client_id=None, direct=True)
    inside = _make(c, w, "meera", ["karan"], with_client=False)
    r = c.post(f"/api/messages/chats/{inside}/members", headers=w["meera"], json={"user_ids": [w["ids"]["owner"]]})
    assert r.status_code == 400
    people = c.get("/api/messages/people", headers=w["meera"], params={"client_id": w["one"], "with_client": True}).json()
    assert {p["id"] for p in people if p["client"]} == {w["ids"]["owner"], w["ids"]["clerk"]}
    assert not any(p["client"] for p in c.get("/api/messages/people", headers=w["meera"], params={"client_id": w["one"]}).json())


def test_a_client_reaches_only_their_groups(c, w):
    inside = _make(c, w, "meera", ["karan"], with_client=False, name="Internal")
    m = _say(c, w, "meera", inside, "ITC doubt", files=[("note.pdf", PDF)]).json()["id"]
    f = _read(c, w, "meera", inside).json()["messages"][-1]["files"][0]["id"]
    g = _make(c, w, "meera", ["clerk"], name="Clerk only")
    _say(c, w, "meera", g, "Hello")
    for who in ("owner", "other"):
        for x in (inside, g):
            assert _read(c, w, who, x).status_code == 404 and _say(c, w, who, x, "hi").status_code == 404
            assert c.post(f"/api/portal/chats/{x}/read", headers=w[who], json={"last_id": 1}).status_code == 404
    assert c.get(f"/api/portal/chat-files/{f}", headers=w["clerk"]).status_code == 404
    assert c.patch(f"/api/portal/chats/{g}/messages/{m}", headers=w["clerk"], json={"body": "x"}).status_code == 404  # a message of another group
    assert _say(c, w, "clerk", g, "x", reply_to=m).status_code == 404
    assert _chats(c, w, "other").status_code == 404 and _chats(c, w, "other", "two").json() == []
    assert {x["name"] for x in _chats(c, w, "owner").json()} & {"Internal", "Clerk only"} == set()


def test_taken_out_or_login_taken_away(c, w):
    g = _make(c, w, "meera", ["owner", "clerk"], name="Leaving")
    _say(c, w, "meera", g, "Old")
    assert c.delete(f"/api/messages/chats/{g}/members/{w['ids']['clerk']}", headers=w["meera"]).status_code == 200
    assert _read(c, w, "clerk", g).status_code == 404
    c.post(f"/api/messages/chats/{g}/members", headers=w["meera"], json={"user_ids": [w["ids"]["clerk"]]})
    _say(c, w, "meera", g, "New")
    assert _bodies(c, w, "clerk", g) == ["New"]
    # their login for this company goes: closed at once, and staff see it
    r = _add(c, w["admin"], w["one"], "temp@client.example.com", "staff")
    h, _ = _join(c, r["invite_key"])
    c.post(f"/api/messages/chats/{g}/members", headers=w["meera"], json={"user_ids": [-r["id"]], "show_old": True})
    assert c.get(f"/api/portal/chats/{g}/messages", headers=h).status_code == 200
    c.delete(f"/api/clients/{w['one']}/portal/users/{r['id']}", headers=w["admin"])
    assert c.get(f"/api/portal/chats/{g}/messages", headers=h).status_code == 404
    assert next(p for p in c.get(f"/api/messages/chats/{g}", headers=w["meera"]).json()["members"] if p["id"] == -r["id"])["off"]
    assert len(next(x for x in _chats(c, w, "owner").json() if x["id"] == g)["people"]) == 3


def test_the_partner_reads_and_the_client_is_told(c, w):
    c.put(f"/api/admin/clients/{w['one']}/partner", headers=w["admin"], json={"user_id": w["ids"]["karan"]})
    g = _make(c, w, "meera", ["owner"], name="Partner")
    _say(c, w, "owner", g, "Fee is high")
    assert _bodies(c, w, "karan", g) == ["Fee is high"]
    assert "Karan" in {p["name"] for p in next(x for x in _chats(c, w, "owner").json() if x["id"] == g)["people"]}
    c.put(f"/api/admin/clients/{w['one']}/partner", headers=w["admin"], json={"user_id": None})


def test_a_client_corrects_and_deletes_only_their_own(c, w):
    g = _make(c, w, "admin", ["owner", "clerk"], name="Own")
    m = _say(c, w, "owner", g, "14,200").json()["id"]
    url = f"/api/portal/chats/{g}/messages/{m}"
    assert c.patch(url, headers=w["clerk"], json={"body": "x"}).status_code == 403 and c.delete(url, headers=w["clerk"]).status_code == 403
    assert c.delete(f"/api/messages/chats/{g}/messages/{m}", headers=w["admin"]).status_code == 403
    assert c.patch(url, headers=w["owner"], json={"body": "12,400"}).status_code == 200
    assert c.delete(url, headers=w["owner"]).status_code == 200
    assert _read(c, w, "clerk", g).json()["messages"][-1]["body"] == ""
    assert _read(c, w, "admin", g).json()["messages"][-1]["was"] == "14,200"


def test_files_for_the_admin_only_stay_so(c, w):
    g = _make(c, w, "meera", ["owner", "clerk"], name="Docs")
    secret = _doc(c, w["admin"], w["one"], admin_only=True, name="salary.pdf")
    shown = _doc(c, w["admin"], w["one"], admin_only=False, name="coi.pdf", data=PDF + b"1")
    assert secret.status_code == shown.status_code == 200
    docs = {d["filename"]: d["id"] for d in c.get(f"/api/clients/{w['one']}/portal", headers=w["admin"]).json()["folder"]}
    assert [d["filename"] for d in c.get(f"/api/messages/chats/{g}/client-files", headers=w["meera"]).json()] == ["coi.pdf"]
    assert _say(c, w, "meera", g, "", doc_ids=[docs["salary.pdf"]]).status_code == 400
    assert _say(c, w, "meera", g, "", doc_ids=[docs["coi.pdf"]]).status_code == 200


def test_what_the_client_sends_goes_to_their_folder(c, w):
    g = _make(c, w, "meera", ["owner", "clerk"], name="Bills")
    _say(c, w, "owner", g, files=[("bill.pdf", PDF + b"2")])
    f = _read(c, w, "meera", g).json()["messages"][-1]["files"][0]["id"]
    r = c.post(f"/api/messages/files/{f}/save", headers=w["meera"], json={"to": "folder"})
    assert r.status_code == 200, r.text
    assert c.post(f"/api/messages/files/{f}/save", headers=w["meera"], json={"to": "folder"}).status_code == 409
    d = c.get(f"/api/portal/folders/{r.json()['folder_id']}/files", headers=w["owner"]).json()
    d = d["files"] if isinstance(d, dict) else d
    assert [x["filename"] for x in d] == ["bill.pdf"] and c.get(f"/api/portal/docs/{d[0]['id']}/file", headers=w["owner"]).content == PDF + b"2"
    assert c.get(f"/api/portal/folders/{r.json()['folder_id']}/files", headers=w["clerk"]).status_code == 404  # shown to the admin first
    _say(c, w, "meera", g, files=[("ours.pdf", PDF + b"3")])
    f = _read(c, w, "meera", g).json()["messages"][-1]["files"][0]["id"]
    assert c.post(f"/api/messages/files/{f}/save", headers=w["meera"], json={"to": "folder"}).status_code == 400
    assert _say(c, w, "owner", g, files=[("x.exe", b"MZ")]).status_code == 400


def test_ticks_show_sent_delivered_and_read(c, w):
    g = _make(c, w, "meera", ["owner", "clerk"], name="Ticks")
    m = _say(c, w, "meera", g, "Please send the bills").json()["id"]
    msg = lambda who: _read(c, w, who, g).json()["messages"][-1]["tick"]  # noqa: E731
    row = lambda who: next(x for x in (c.get("/api/messages/chats", headers=w[who]) if who == "meera" else _chats(c, w, who)).json() if x["id"] == g)["last"]["tick"]  # noqa: E731
    assert msg("meera") == "sent" == row("meera")
    _chats(c, w, "owner")
    assert msg("meera") == "sent"  # one of the two has it
    _chats(c, w, "clerk")
    assert msg("meera") == "delivered" == row("meera")
    assert msg("owner") is None and row("owner") is None  # only the writer sees how far it got
    for who in ("owner", "clerk"):
        c.post(f"/api/portal/chats/{g}/read", headers=w[who], json={"last_id": m})
    assert msg("meera") == "read" == row("meera")

    # the other way, with the staff member on some other page of the app
    _say(c, w, "owner", g, "Sent")
    _chats(c, w, "clerk")
    assert msg("owner") == "sent"
    c.get("/api/messages/unread", headers=w["meera"])
    assert msg("owner") == "delivered" == row("owner")

    # nobody waits for a person who joined later, or who can't open it any more
    n = _say(c, w, "meera", g, "Second").json()["id"]
    c.post(f"/api/portal/chats/{g}/read", headers=w["owner"], json={"last_id": n})
    assert msg("meera") == "sent"
    c.delete(f"/api/messages/chats/{g}/members/{w['ids']['clerk']}", headers=w["meera"])
    c.post(f"/api/messages/chats/{g}/members", headers=w["meera"], json={"user_ids": [w["ids"]["karan"]]})
    got = {x["id"]: x["tick"] for x in _read(c, w, "meera", g).json()["messages"]}
    assert got[n] == "read"


def test_a_deleted_client_takes_these_along(c, w):
    cid = c.post("/api/admin/clients", headers=w["admin"], json={"name": "Group Gone"}).json()["id"]
    r = _add(c, w["admin"], cid, "gone@client.example.com", "staff")
    w["ids"]["gone"] = -r["id"]
    h, _ = _join(c, r["invite_key"])
    g = _make(c, w, "admin", ["gone"], client_id=cid)
    assert c.post(f"/api/portal/chats/{g}/messages", headers=h, data={"body": "hi"}, files=[("files", ("a.pdf", PDF))]).status_code == 200
    r = c.post(f"/api/admin/clients/{cid}/delete", headers=w["admin"], json={"confirm_name": "Group Gone"})
    assert r.status_code == 200, r.text
