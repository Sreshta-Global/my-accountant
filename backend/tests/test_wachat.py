"""WhatsApp in Messages: who sees a conversation, what goes out, how far it got, and that nothing goes twice."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import db_session
from app.main import app
from app.portal import wachat, watemplates, whatsapp
from tests.test_portal import PDF, _staff
from tests.test_whatsapp import JPG, _take

PW = "ChangeMe-2026!"
AMIT, NEW = "919845033333", "919845044444"


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def w(c):
    """Priya works on the first client, Asha on the second."""
    admin = _staff(c, "admin@sreshta.local")
    x = {"admin": admin}
    x["one"], x["two"] = (c.post("/api/admin/clients", headers=admin, json={"name": n}).json()["id"] for n in ("Wa One", "Wa Two"))
    for n, cid in (("priya", x["one"]), ("asha", x["two"])):
        i = c.post("/api/admin/users", headers=admin, json={"name": n.title(), "email": f"{n}@wa.test", "password": PW}).json()["id"]
        x[n] = _staff(c, f"{n}@wa.test")
        assert c.put(f"/api/admin/users/{i}/grants", headers=admin, json={"client_id": cid, "permissions": ["bills:view", "bills:prepare"]}).status_code == 200
    x["contact"] = c.post(f"/api/clients/{x['one']}/contacts", headers=admin, json={"name": "Amit Shah", "mobile": "98450 33333"}).json()["id"]
    r = c.put("/api/admin/whatsapp", headers=admin, json={"number": "98450 99999", "authkey": "sample-auth-key-1"})
    x["key"] = {"X-Webhook-Key": r.json()["key"]}
    yield x
    c.delete("/api/admin/whatsapp", headers=admin)


@pytest.fixture(autouse=True)
def msg91(monkeypatch):
    m = {"sent": [], "files": {}, "error": None, "calls": [], "templates": []}

    def post(url, key, body):
        m["sent"].append((url, body))
        return ({}, m["error"]) if m["error"] else ({"req": f"req{len(m['sent'])}-{body.get('text', '')[-6:]}"}, None)

    def call(method, url, a, body=None):
        m["calls"].append((method, body))
        return {"data": m["templates"]}

    monkeypatch.setattr(wachat, "post", post)
    monkeypatch.setattr(watemplates, "_call", call)
    monkeypatch.setattr(whatsapp, "fetch", lambda url, key: m["files"][url])
    monkeypatch.setattr(whatsapp, "send", lambda *a: None)
    return m


def _hook(c, w, **body):
    r = c.post("/api/hooks/whatsapp", headers=w["key"], json={"customerNumber": AMIT, "customerName": "Amit", "contentType": "text", **body})
    assert r.status_code == 200, r.text
    return r.json()["taken"]


def _chats(c, w, who):
    return {x["name"]: x for x in c.get("/api/messages/chats", headers=w[who]).json() if x["kind"] == "whatsapp"}


def _page(c, w, who, g):
    return c.get(f"/api/messages/chats/{g}/messages", headers=w[who]).json()["messages"]


def _say(c, w, who, g, body="", files=(), **data):
    return c.post(f"/api/messages/chats/{g}/messages", headers=w[who], data={"body": body, **data}, files=[("files", f) for f in files] or None)


def _sql(q, **kw):
    with db_session(platform_admin=True) as db:
        return db.execute(text(q), kw)


def test_a_client_writes_and_only_their_staff_have_it(c, w):
    assert _hook(c, w, uuid="w1", text="[1] Good morning") and not _hook(c, w, uuid="w1", text="[1] Good morning")
    x = _chats(c, w, "priya")["Amit Shah"]
    assert (x["unread"], x["client"], x["last"]["text"], x["last"]["from_client"]) == (1, "Wa One", "[1] Good morning", True)
    assert "Amit Shah" in _chats(c, w, "admin") and not _chats(c, w, "asha")
    for r in (c.get(f"/api/messages/chats/{x['id']}", headers=w["asha"]), _say(c, w, "asha", x["id"], "hi"), c.get(f"/api/messages/chats/{x['id']}/messages", headers=w["asha"])):
        assert r.status_code == 404
    assert c.get("/api/messages/search?q=morning", headers=w["asha"]).json()["hits"] == []
    assert c.get("/api/messages/search?q=morning", headers=w["priya"]).json()["hits"][0]["by"]["name"] == "Amit Shah"
    d = c.get(f"/api/messages/chats/{x['id']}", headers=w["priya"]).json()
    assert d["wa"]["number"] == "+91 98450 33333" and d["wa"]["until"] and not d["manages"]
    assert [m["name"] for m in d["members"]][0] == "Amit Shah" and "Asha" not in {m["name"] for m in d["members"]}
    assert c.patch(f"/api/messages/chats/{x['id']}", headers=w["admin"], json={"name": "x"}).status_code == 403


def test_a_reply_goes_once_with_the_name_and_its_ticks(c, w, msg91):
    g = _chats(c, w, "priya")["Amit Shah"]["id"]
    asked = _page(c, w, "priya", g)[0]["id"]
    r = _say(c, w, "priya", g, "Send the statement", reply_to=asked)
    assert r.status_code == 200, r.text
    url, body = msg91["sent"][0]
    assert body == {"integrated_number": "919845099999", "recipient_number": AMIT, "content_type": "text", "text": "*Priya*\n> [1] Good morning\nSend the statement"}
    wachat.deliver(_sql("SELECT firm_id FROM wa_accounts").scalar(), [r.json()["id"]])
    assert len(msg91["sent"]) == 1
    tick = lambda who="priya": _page(c, w, who, g)[-1]["tick"]  # noqa: E731
    req = _sql("SELECT wa_req FROM chat_messages WHERE id = :i", i=r.json()["id"]).scalar()
    assert tick() == "sent" and not _page(c, w, "priya", g)[-1]["can_edit"]
    for now, want in (("Read", "read"), ("delivered", "read")):
        assert _hook(c, w, uuid="wamid.9", requestId=req, eventName=now, direction="1") and tick("admin") == want
    assert c.delete(f"/api/messages/chats/{g}/messages/{r.json()['id']}", headers=w["priya"]).status_code == 409
    n = len(_page(c, w, "priya", g))
    assert not _hook(c, w, uuid="other", requestId="else", eventName="delivered", direction="1", text="ours") and len(_page(c, w, "priya", g)) == n
    # their answer quotes ours
    _hook(c, w, uuid="w2", messages=json.dumps([{"id": "w2", "from": AMIT, "type": "text", "text": {"body": "Ok"}, "context": {"id": "wamid.9"}}]))
    assert _page(c, w, "priya", g)[-1]["reply"]["text"] == "Send the statement"


def test_one_that_failed_says_why_and_can_go_again(c, w, msg91):
    g = _chats(c, w, "priya")["Amit Shah"]["id"]
    msg91["error"] = "MSG91 did not take it: no balance"
    i = _say(c, w, "priya", g, "Hello").json()["id"]
    m = _page(c, w, "priya", g)[-1]
    assert (m["tick"], m["wa_note"]) == ("failed", msg91["error"])
    msg91["error"] = None
    again = f"/api/messages/chats/{g}/messages/{i}/again"
    assert c.post(again, headers=w["priya"]).status_code == 200 and _page(c, w, "priya", g)[-1]["tick"] == "sent"
    assert c.post(again, headers=w["priya"]).status_code == 409 and len(msg91["sent"]) == 2
    _sql("UPDATE chat_messages SET wa_status = 'going', wa_at = now() - interval '10 minutes' WHERE id = :i", i=i)
    whatsapp.take_all()
    assert _page(c, w, "priya", g)[-1]["wa_note"] == wachat.UNSURE and len(msg91["sent"]) == 2


def test_files_come_into_the_chat_and_the_folder_and_are_kept_once(c, w, msg91):
    g = _chats(c, w, "priya")["Amit Shah"]["id"]
    msg91["files"]["https://f.example.com/1"] = PDF + b"wa"
    _hook(c, w, uuid="f1", contentType="document", url="https://f.example.com/1", filename="Bank.pdf", caption="Here it is")
    m = _page(c, w, "priya", g)[-1]
    assert (m["body"], m["wa_note"], m["files"]) == ("Here it is", wachat.COMING, [])
    _take()
    m = next(x for x in _page(c, w, "priya", g) if x["body"] == "Here it is")
    assert m["wa_note"] is None and m["files"][0]["saved_to"] == ["folder"]
    assert c.get(f"/api/messages/files/{m['files'][0]['id']}", headers=w["priya"]).content == PDF + b"wa"
    key = _sql("SELECT storage_key FROM chat_files WHERE id = :i", i=m["files"][0]["id"]).scalar()
    assert wachat.storage.path(key).stat().st_nlink == 2
    # a file that can't be opened, and a voice note, are said
    msg91["files"]["https://f.example.com/2"] = b"MZ"
    _hook(c, w, uuid="f2", contentType="document", url="https://f.example.com/2", filename="run.exe")
    _hook(c, w, uuid="f3", contentType="audio", url="https://f.example.com/3")
    _take()
    notes = [x["wa_note"] for x in _page(c, w, "priya", g) if x["wa_note"]]
    assert any("run.exe" in n for n in notes) and "Voice message. Open it on the office phone." in notes


def test_files_go_out_one_by_one_behind_a_link_that_closes(c, w, msg91, monkeypatch):
    g = _chats(c, w, "priya")["Amit Shah"]["id"]
    assert _say(c, w, "priya", g, files=[("a.csv", b"a,b")]).status_code == 400 and not msg91["sent"]
    assert _say(c, w, "priya", g, "Two files", files=[("GST cert.pdf", PDF), ("p.jpg", JPG)]).status_code == 200
    one, two = (b for _, b in msg91["sent"])
    assert (one["content_type"], one["caption"], one["filename"]) == ("document", "*Priya*\nTwo files", "GST cert.pdf")
    assert (two["content_type"], two["caption"]) == ("image", "*Priya*")
    path = one["attachment_url"].split("8000", 1)[1]
    r = c.get(path)
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"
    assert c.get(path.replace("file/", "file/x")).status_code == 404
    monkeypatch.setattr(wachat.time, "time", lambda: 9e9)
    assert c.get(path).status_code == 404


def test_after_a_day_only_an_approved_message_goes(c, w, msg91):
    g = _chats(c, w, "priya")["Amit Shah"]["id"]
    _sql("UPDATE chat_groups SET wa_last_in = now() - interval '25 hours' WHERE id = :g", g=g)
    assert _say(c, w, "priya", g, "late").status_code == 409
    base = "/api/admin/whatsapp/ready"
    assert c.get(base, headers=w["priya"]).status_code == 403
    ts = c.get(base, headers=w["admin"]).json()
    assert [t["status"] for t in ts] == ["draft"] * 4 and not msg91["calls"]
    ready = f"/api/messages/chats/{g}/ready"
    assert c.get(ready, headers=w["priya"]).json()["messages"] == []
    t = ts[0]
    assert c.post(f"{base}/{t['id']}/approve", headers=w["admin"]).json()["status"] == "pending"
    sent = msg91["calls"][-1][1]
    assert sent["components"][0]["text"].startswith("Dear {{1}}, we need this for {{2}}: {{3}}, for {{4}}.")
    assert len(sent["components"][0]["example"]["body_text"][0]) == 6
    assert c.post(ready, headers=w["priya"], json={"template_id": t["id"]}).status_code == 409
    msg91["templates"] = [{"name": sent["template_name"], "namespace": "ns1", "languages": [{"language": "en", "status": "APPROVED"}]}]
    m = c.get(ready, headers=w["priya"]).json()["messages"][0]
    assert m["ask"] == ["What do you need?", "For which period?"]
    vals = {"What do you need?": "Bank\n statement", "For which period?": "Nov 2026", "Name": "Someone else"}
    assert c.post(ready, headers=w["priya"], json={"template_id": t["id"], "values": {"What do you need?": "x"}}).status_code == 400
    assert c.post(ready, headers=w["priya"], json={"template_id": t["id"], "values": vals}).status_code == 200
    x = msg91["sent"][-1][1]["payload"]["template"]
    assert x["namespace"] == "ns1" and x["to_and_components"][0]["to"] == [AMIT]
    assert [v["value"] for v in x["to_and_components"][0]["components"].values()][:4] == ["Amit Shah", "Wa One", "Bank statement", "Nov 2026"]
    assert "Bank statement, for Nov 2026" in _page(c, w, "priya", g)[-1]["body"]
    # new words need approval again
    r = c.put(f"{base}/{t['id']}", headers=w["admin"], json={"title": "Docs", "hint": "", "body": t["body"] + " Regards."})
    assert r.json()["status"] == "draft"
    for bad in ("[Name] please send it to us today", "Please send it to us today [Name].", "Hello dear [Name] [Company] send it", "short"):
        assert c.put(f"{base}/{t['id']}", headers=w["admin"], json={"title": "Docs", "body": bad}).status_code == 400


def test_an_unknown_number_is_given_to_a_client(c, w, msg91):
    msg91["files"]["https://f.example.com/9"] = PDF + b"new"
    _hook(c, w, uuid="n1", customerNumber=NEW, customerName="Kiran", text="Hello")
    _hook(c, w, uuid="n2", customerNumber=NEW, customerName="Kiran", contentType="document", url="https://f.example.com/9", filename="n.pdf")
    _take()
    assert "Kiran" not in _chats(c, w, "priya") and "Kiran" not in _chats(c, w, "asha")
    g = _chats(c, w, "admin")["Kiran"]["id"]
    assert _say(c, w, "admin", g, "hi").status_code == 409
    url = f"/api/messages/chats/{g}/client"
    assert c.post(url, headers=w["asha"], json={"client_id": w["two"]}).status_code == 404
    assert c.post(url, headers=w["admin"], json={"client_id": w["one"]}).json()["files"] == 1
    assert "Kiran" in _chats(c, w, "priya") and "Kiran" not in _chats(c, w, "asha")
    f = next(x for x in _page(c, w, "priya", g) if x["files"])["files"][0]
    assert f["saved_to"] == ["folder"] and wachat.storage.path(_sql("SELECT storage_key FROM chat_files WHERE id = :i", i=f["id"]).scalar()).stat().st_nlink == 2
    # put right: it was the other client's
    assert c.post(url, headers=w["priya"], json={"client_id": w["two"]}).status_code == 403
    assert c.post(url, headers=w["admin"], json={"client_id": w["two"]}).status_code == 200
    assert "Kiran" not in _chats(c, w, "priya") and "Kiran" in _chats(c, w, "asha")
    assert not [k for k in c.get(f"/api/clients/{w['one']}/contacts", headers=w["admin"]).json()["contacts"] if k["mobile"] == NEW]
    assert _say(c, w, "asha", g, "Hello Kiran").status_code == 200


def test_not_a_client_is_hidden_and_nothing_more_kept(c, w):
    who = "919845055555"
    _hook(c, w, uuid="p1", customerNumber=who, customerName="Mum", text="Dinner?")
    g = _chats(c, w, "admin")["Mum"]["id"]
    assert c.post(f"/api/messages/chats/{g}/not-client", headers=w["admin"]).status_code == 200
    assert not _hook(c, w, uuid="p2", customerNumber=who, text="private") and "Mum" not in _chats(c, w, "admin")
    assert _sql("SELECT count(*) FROM chat_messages WHERE body = 'private'").scalar() == 0
    c.post(f"/api/clients/{w['one']}/contacts", headers=w["admin"], json={"name": "Mum", "mobile": who})
    assert "Mum" in _chats(c, w, "priya")


def test_staff_start_a_chat_with_a_saved_contact(c, w, msg91):
    k = c.post(f"/api/clients/{w['two']}/contacts", headers=w["admin"], json={"name": "Lata", "mobile": "9845066666"}).json()["id"]
    assert c.post("/api/messages/whatsapp", headers=w["priya"], json={"contact_id": k}).status_code == 403
    g = c.post("/api/messages/whatsapp", headers=w["asha"], json={"contact_id": k}).json()["id"]
    assert c.post("/api/messages/whatsapp", headers=w["asha"], json={"contact_id": k}).json()["id"] == g
    assert _say(c, w, "asha", g, "hi").status_code == 409 and not msg91["sent"]
    assert c.get(f"/api/messages/chats/{g}", headers=w["asha"]).json()["wa"]["until"] is None
    assert c.get(f"/api/messages/whatsapp/people?client_id={w['two']}", headers=w["asha"]).json()["connected"]


def test_deleting_the_client_takes_its_chats(c, w):
    r = c.post(f"/api/admin/clients/{w['two']}/delete", headers=w["admin"], json={"confirm_name": "Wa Two"})
    assert r.status_code == 200, r.text
    assert _sql("SELECT count(*) FROM chat_groups WHERE client_id = :i", i=w["two"]).scalar() == 0


@pytest.mark.parametrize("body,want", [
    ({"contentType": "text", "text": "Hi", "uuid": "a"}, "Hi"),
    ({"messages": [{"id": "a", "type": "button", "button": {"text": "Yes"}}]}, "Yes"),
    ({"messages": [{"id": "a", "type": "interactive", "interactive": {"button_reply": {"id": "1", "title": "No"}}}]}, "No"),
    ({"contentType": "reaction", "uuid": "a", "reaction": "x"}, None),
    ({"contentType": "text", "text": "ours", "uuid": "a", "direction": 1}, None),
    ({"contentType": "text", "text": "ours", "uuid": "a", "templateName": "t"}, None),
])
def test_what_msg91_tells_is_understood(body, want):
    m = whatsapp.said({"customerNumber": AMIT, **body})
    assert (m and m["text"]) == want
