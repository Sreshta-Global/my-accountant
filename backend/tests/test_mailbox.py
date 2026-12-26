"""Bills by email: whose they are, where they go, and what never happens on its own."""

from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.portal import mailbox
from tests.test_portal import PDF, _add, _join, _staff

public = mailbox._public  # before the fake mailbox takes its place


class FakeBox:
    """An IMAP server's answers, as imaplib gives them."""

    def __init__(self):
        self.mails, self.validity, self.changed = {}, 7, []

    def add(self, raw):
        self.mails[max(self.mails, default=0) + 1] = raw

    def login(self, user, password):
        if password != "right":
            raise mailbox.imaplib.IMAP4.error("no")

    def select(self, box, readonly=False):
        assert readonly
        return "OK", [b"1"]

    def response(self, code):
        return code, [str(self.validity).encode()]

    def uid(self, cmd, *a):
        if cmd == "SEARCH":
            if a[1] == "UID":
                first = int(a[2].split(":")[0])
                got = [u for u in self.mails if u >= first] or ([max(self.mails)] if self.mails else [])
            else:
                got = list(self.mails)
            return "OK", [" ".join(map(str, got)).encode()]
        assert cmd == "FETCH" and "PEEK" in a[1] or "SIZE" in a[1], "the mailbox is only read"
        raw = self.mails.get(int(a[0]))
        if raw is None:
            return "OK", [None]
        if "SIZE" in a[1]:
            return "OK", [f"1 (UID {a[0]} RFC822.SIZE {len(raw)})".encode()]
        return "OK", [(b"1 (BODY[] {1}", raw), b")"]

    def logout(self):
        pass


def _mail(sender, *atts, subject="Bills", auth=None, text="Please find the bills"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, "bills@firm.example.com", subject
    if auth:
        m["Authentication-Results"] = auth
    m.set_content(text)
    for name, data, *kw in atts:
        m.add_attachment(data, maintype="image" if name.endswith("png") else "application", subtype="png" if name.endswith("png") else "octet-stream", filename=name, **(kw[0] if kw else {}))
    return m.as_bytes()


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
def cos(c, admin):
    return [c.post("/api/admin/clients", headers=admin, json={"name": n}).json()["id"] for n in ("Mail One", "Mail Two")]


@pytest.fixture(scope="module")
def box(c, admin):
    mp = pytest.MonkeyPatch()
    b = FakeBox()
    mp.setattr(mailbox, "_public", lambda host: None)
    mp.setattr(mailbox.imaplib, "IMAP4_SSL", lambda *a, **k: b)
    b.add(_mail("old@one.example.com", ("old.pdf", PDF)))  # there before it was connected
    body = {"address": "bills@firm.example.com", "host": "mail.firm.example.com", "password": "wrong"}
    r = c.put("/api/admin/mailbox", headers=admin, json=body)
    assert r.status_code == 400 and "did not accept" in r.json()["detail"]
    assert c.get("/api/admin/mailbox", headers=admin).json() == {"connected": False}
    r = c.put("/api/admin/mailbox", headers=admin, json={**body, "password": "right"})
    assert r.status_code == 200 and "right" not in r.text, r.text
    yield b
    mp.undo()


def _check(c, admin):
    r = c.post("/api/admin/mailbox/check", headers=admin)
    assert r.status_code == 200, r.text
    return r.json()


def _items(c, h):
    return c.get("/api/mail-items", headers=h).json()


def _folder(c, admin, cid):
    return {f["name"]: f for f in c.get(f"/api/clients/{cid}/portal/folders", headers=admin).json()["folders"]}


def _contact(c, h, cid, **kw):
    return c.post(f"/api/clients/{cid}/contacts", headers=h, json={"name": "Ravi", **kw})


def test_contacts_are_checked_and_kept_apart(c, admin, staff, cos):
    a = cos[0]
    r = _contact(c, admin, a, email="Ravi@One.example.com", mobile="98450 12345")
    assert r.json()["email"] == "ravi@one.example.com" and r.json()["mobile"] == "919845012345"
    assert _contact(c, admin, a, email="ravi@one.example.com").status_code == 409
    assert _contact(c, admin, a, mobile="+91 9845012345").status_code == 409
    assert _contact(c, admin, a, mobile="12345").status_code == 400
    assert _contact(c, admin, a, mobile="+91 98450").status_code == 400
    assert _contact(c, admin, a).status_code == 400
    assert _contact(c, admin, a, mobile="+971 50 123 4567").json()["mobile"] == "971501234567"
    assert _contact(c, staff, a, email="x@one.example.com").status_code == 403
    assert c.get(f"/api/clients/{a}/contacts", headers=staff).status_code == 403
    k = c.get(f"/api/clients/{a}/contacts", headers=admin).json()["contacts"][0]
    assert c.put(f"/api/contacts/{k['id']}", headers=staff, json={"name": "X", "mobile": "9845012345"}).status_code == 403


def test_a_known_sender_goes_to_the_months_folder(c, admin, cos, box):
    a = cos[0]
    box.add(_mail("Ravi K <RAVI@one.example.com>", ("bill 1.pdf", PDF), ("run.exe", b"MZ"), ("bills.zip", b"PK\x03\x04")))
    assert _check(c, admin)["read"] == 1  # not the old one
    f = _folder(c, admin, a)["Bills by email"]
    assert f["sent"] == 1 and f["admin_only"] and f["parent_id"]
    d = c.get(f"/api/clients/{a}/portal/files?folder_id={f['id']}", headers=admin).json()[0]
    assert (d["filename"], d["via"], d["sender"], d["status"]) == ("bill 1.pdf", "email", "ravi@one.example.com", "sent")
    assert any(r["client_id"] == a and r["path"][-1] == "Bills by email" for r in c.get("/api/portal-inbox", headers=admin).json())
    it = _items(c, admin)["recent"][0]
    assert it["added"] == 1 and {p["filename"] for p in it["problems"]} == {"run.exe", "bills.zip"}
    assert c.post(f"/api/clients/{a}/portal/receive", headers=admin, json={"doc_ids": [d["id"]]}).status_code == 200
    assert _check(c, admin)["read"] == 0


def test_the_same_bill_twice_is_kept_once_and_logos_are_left(c, admin, cos, box):
    box.add(_mail("ravi@one.example.com", ("again.pdf", PDF), ("logo.png", b"\x89PNG\r\n\x1a\n" + b"x" * 500, {"disposition": "inline"}), subject="Second"))
    _check(c, admin)
    it = _items(c, admin)["recent"][0]
    assert (it["added"], it["same"], it["problems"]) == (0, 1, [])


def test_a_renumbered_mailbox_takes_nothing_twice(c, admin, cos, box):
    before = _folder(c, admin, cos[0])["Bills by email"]["files"]
    box.mails.pop(1)
    box.validity = 8
    assert _check(c, admin)["read"] == 0
    assert _folder(c, admin, cos[0])["Bills by email"]["files"] == before


def test_an_unknown_sender_waits_for_a_person(c, admin, staff, cos, box):
    b = cos[1]
    for i in (1, 2):
        box.add(_mail("Asha <asha@two.example.com>", (f"u{i}.pdf", PDF + str(i).encode()), subject=f"New {i}"))
    _check(c, admin)
    w = _items(c, admin)["waiting"]
    assert [x["reason"] for x in w] == ["unknown", "unknown"] and "Bills by email" not in _folder(c, admin, b)
    assert _items(c, staff)["waiting"] == []
    url = f"/api/mail-items/{w[0]['id']}"
    file = f"{url}/files/{w[0]['files'][0]['id']}"
    assert c.get(file, headers=admin).content.startswith(PDF) and c.get(file, headers=staff).status_code == 404
    assert c.post(f"{url}/file", headers=staff, json={"client_id": b}).status_code == 404
    r = c.post(f"{url}/file", headers=admin, json={"client_id": b, "remember": True}).json()
    assert (r["emails"], r["files"]) == (2, 2)
    assert _items(c, admin)["waiting"] == [] and _folder(c, admin, b)["Bills by email"]["sent"] == 2
    assert c.post(f"{url}/file", headers=admin, json={"client_id": b}).status_code == 409
    box.add(_mail("asha@two.example.com", ("u3.pdf", PDF + b"3")))
    _check(c, admin)
    assert _folder(c, admin, b)["Bills by email"]["sent"] == 3


def test_someone_of_two_companies_and_a_doubtful_sender_wait(c, admin, cos, box):
    _contact(c, admin, cos[1], email="ravi@one.example.com")
    box.add(_mail("ravi@one.example.com", ("x.pdf", PDF + b"x"), subject="Which"))
    box.add(_mail("asha@two.example.com", ("y.pdf", PDF + b"y"), subject="Fake", auth="mx.example; spf=fail; dkim=none; dmarc=fail"))
    box.add(_mail("bills@firm.example.com", ("z.pdf", PDF + b"z"), subject="Fwd"))
    _check(c, admin)
    w = {x["subject"]: x for x in _items(c, admin)["waiting"]}
    assert {k: x["reason"] for k, x in w.items()} == {"Which": "several", "Fake": "unsure", "Fwd": "team"}
    assert sorted(w["Which"]["options"]) == sorted(cos)
    assert c.post(f"/api/mail-items/{w['Fake']['id']}/file", headers=admin, json={"client_id": cos[1], "remember": True}).status_code == 400
    assert c.post(f"/api/mail-items/{w['Fake']['id']}/drop", headers=admin).status_code == 200
    assert c.post(f"/api/mail-items/{w['Which']['id']}/file", headers=admin, json={"client_id": cos[0]}).json()["files"] == 1


def test_client_staff_see_emailed_bills_only_when_allowed(c, admin, cos, box):
    a = cos[0]
    boss = _join(c, _add(c, admin, a, "boss@mail-one.example.com", "admin")["invite_key"], mfa=True)[0]
    clerk = _join(c, _add(c, admin, a, "clerk@mail-one.example.com", "staff")["invite_key"])[0]
    names = lambda h: {f["name"] for f in c.get(f"/api/portal/companies/{a}/home", headers=h).json()["folders"]}  # noqa: E731
    assert "Bills by email" in names(boss) and "Bills by email" not in names(clerk)
    box.add(_mail("boss@mail-one.example.com", ("login.pdf", PDF + b"login")))  # a client login's address counts too
    _check(c, admin)
    f = _folder(c, admin, a)["Bills by email"]["id"]
    d = next(x for x in c.get(f"/api/clients/{a}/portal/files?folder_id={f}", headers=admin).json() if x["filename"] == "login.pdf")
    assert c.post(f"/api/portal-docs/{d['id']}/again", headers=admin, json={"reply": "Too dark"}).status_code == 200
    assert c.delete(f"/api/portal/docs/{d['id']}", headers=boss).status_code == 200


def test_a_broken_email_does_not_stop_the_rest(c, admin, cos, box):
    box.add(b"\xff\xfe garbage \x00\x01")
    box.add(_mail("asha@two.example.com", ("after.pdf", PDF + b"after")))
    assert _check(c, admin)["read"] == 2
    assert _items(c, admin)["recent"][0]["added"] == 1


def test_only_firm_admins_touch_the_mailbox_and_only_on_the_internet(c, admin, staff, box):
    for method, url in (("GET", "/api/admin/mailbox"), ("POST", "/api/admin/mailbox/check"), ("DELETE", "/api/admin/mailbox")):
        assert c.request(method, url, headers=staff).status_code == 403
    with pytest.MonkeyPatch.context() as mp:
        for ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1"):
            mp.setattr(mailbox.socket, "getaddrinfo", lambda *a, _ip=ip, **k: [(0, 0, 0, "", (_ip, 993))])
            with pytest.raises(mailbox.MailError):
                public("db")


def test_all_goes_with_the_client(c, admin, cos, box):
    r = c.post(f"/api/admin/clients/{cos[1]}/delete", headers=admin, json={"confirm_name": "Mail Two"})
    assert r.status_code == 200, r.text
    assert all(cos[1] not in x["options"] for x in _items(c, admin)["waiting"])
    assert c.delete("/api/admin/mailbox", headers=admin).status_code == 200
