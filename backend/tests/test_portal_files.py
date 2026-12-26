"""Clients' own folders, and what the firm does with the files in them."""

import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.portal import folders
from tests.test_portal import PDF, _add, _ask, _join, _staff


def _pdf(n):
    return PDF + str(n).encode()


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def admin(c):
    return _staff(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def co(c, admin):
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Folder Co"}).json()["id"]
    org = c.post(f"/api/admin/clients/{cid}/orgs", headers=admin, json={"name": "Folder Co books"})
    assert org.status_code == 200, org.text
    return {"id": cid, "org": org.json()["id"]}


@pytest.fixture(scope="module")
def boss(c, admin, co):
    return _join(c, _add(c, admin, co["id"], "boss@folder.example.com", "admin")["invite_key"], mfa=True)[0]


@pytest.fixture(scope="module")
def clerk(c, admin, co):
    return _join(c, _add(c, admin, co["id"], "clerk@folder.example.com", "staff")["invite_key"])[0]


@pytest.fixture(scope="module")
def other(c, admin):
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Other Folder Co"}).json()["id"]
    return _join(c, _add(c, admin, cid, "boss@other-folder.example.com", "admin")["invite_key"], mfa=True)[0]


def _make(c, h, co, name, parent=None, **kw):
    r = c.post(f"/api/portal/companies/{co['id']}/folders", headers=h, json={"name": name, "parent_id": parent, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _send(c, h, fid, *names, data=None, **form):
    return c.post(f"/api/portal/folders/{fid}/files", headers=h, data=form, files=[("files", (n, data or _pdf(n))) for n in names])


def _files(c, h, fid):
    return c.get(f"/api/portal/folders/{fid}/files", headers=h).json()


def _tree(c, h, co):
    return {f["name"]: f for f in c.get(f"/api/portal/companies/{co['id']}/home", headers=h).json()["folders"]}


def _firm(c, admin, co, fid):
    return c.get(f"/api/clients/{co['id']}/portal/files?folder_id={fid}", headers=admin).json()


def _ready(c, admin, kind, bid):
    for _ in range(100):
        if c.get(f"/api/{kind}-batches/{bid}", headers=admin).json()["status"] != "running":
            return
        time.sleep(0.1)
    raise AssertionError("still being read")


def test_folders_inside_folders(c, co, boss, clerk):
    nov = _make(c, clerk, co, "  November:2026/ ")
    assert _make(c, clerk, co, "november 2026") == nov  # the same name opens the same folder
    bills = _make(c, clerk, co, "Purchase bills", nov)
    assert _send(c, clerk, bills, "a.pdf", "b.pdf").json() == {"ok": True, "added": 2, "same": 0}
    assert _send(c, clerk, bills, "again.pdf", data=_pdf("a.pdf")).json()["same"] == 1
    t = _tree(c, boss, co)
    assert t["Purchase bills"]["parent_id"] == nov and t["Purchase bills"]["files"] == 2
    assert [f["filename"] for f in _files(c, boss, bills)] == ["a.pdf", "b.pdf"]
    assert c.delete(f"/api/portal/folders/{bills}", headers=clerk).status_code == 409  # not empty
    spare = _make(c, clerk, co, "Spare", nov)
    assert c.patch(f"/api/portal/folders/{spare}", headers=clerk, json={"name": "PURCHASE BILLS"}).status_code == 409
    assert c.patch(f"/api/portal/folders/{spare}", headers=clerk, json={"name": "Petty cash"}).status_code == 200
    assert c.delete(f"/api/portal/folders/{spare}", headers=clerk).status_code == 200
    for bad in ("", " ../ ", "..."):
        assert c.post(f"/api/portal/companies/{co['id']}/folders", headers=clerk, json={"name": bad}).status_code == 400
    p = nov
    for i in range(folders.MAX_DEPTH - 1):
        p = _make(c, clerk, co, f"deep {i}", p)
    assert c.post(f"/api/portal/companies/{co['id']}/folders", headers=clerk, json={"name": "too deep", "parent_id": p}).status_code == 400
    assert _send(c, clerk, bills, "bills.zip", data=b"PK\x03\x04").status_code == 400


def test_a_private_folder_is_hidden_from_client_staff(c, co, boss, clerk):
    top = _make(c, clerk, co, "Payroll")
    sub = _make(c, clerk, co, "Slips", top)
    _send(c, clerk, sub, "slip.pdf")
    did = _files(c, clerk, sub)[0]["id"]
    assert c.patch(f"/api/portal/folders/{top}", headers=clerk, json={"private": True}).status_code == 403
    assert c.patch(f"/api/portal/folders/{top}", headers=boss, json={"private": True}).status_code == 200
    assert "Payroll" not in _tree(c, clerk, co) and "Slips" not in _tree(c, clerk, co)
    for method, url in (("GET", f"/api/portal/folders/{sub}/files"), ("GET", f"/api/portal/docs/{did}/file"), ("DELETE", f"/api/portal/docs/{did}"),
                        ("PATCH", f"/api/portal/folders/{sub}"), ("DELETE", f"/api/portal/folders/{sub}")):
        assert c.request(method, url, headers=clerk, json={} if method == "PATCH" else None).status_code == 404, url
    assert _send(c, clerk, sub, "x.pdf").status_code == 404
    assert c.post(f"/api/portal/companies/{co['id']}/folders", headers=clerk, json={"name": "x", "parent_id": top}).status_code == 404
    assert _send(c, boss, sub, "new.pdf").status_code == 200
    assert c.patch(f"/api/portal/folders/{sub}", headers=boss, json={"private": False}).status_code == 409  # its parent is private
    c.patch(f"/api/portal/folders/{top}", headers=boss, json={"private": False})
    assert len(_files(c, clerk, sub)) == 2


def test_another_company_can_not_reach_a_folder(c, co, clerk, other, admin):
    f = _make(c, clerk, co, "Ours")
    _send(c, clerk, f, "ours.pdf")
    did = _files(c, clerk, f)[0]["id"]
    assert c.get(f"/api/portal/folders/{f}/files", headers=other).status_code == 404
    assert _send(c, other, f, "x.pdf").status_code == 404
    assert c.patch(f"/api/portal/folders/{f}", headers=other, json={"name": "x"}).status_code == 404
    mine = c.get("/api/portal/me", headers=other).json()["companies"][0]["id"]
    assert c.post(f"/api/portal/companies/{mine}/folders", headers=other, json={"name": "x", "parent_id": f}).status_code == 404
    assert c.get(f"/api/clients/{mine}/portal/files?folder_id={f}", headers=admin).status_code == 404
    for act in ("receive", "zip", "saved", "clear"):
        assert c.post(f"/api/clients/{mine}/portal/{act}", headers=admin, json={"doc_ids": [did]}).status_code == 404, act


def test_a_set_of_requests_gets_folders(c, co, admin, clerk):
    url = f"/api/clients/{co['id']}/portal/requests/set"
    body = {"titles": ["Purchase bills", "Sales bills", "Bank statement"], "period": "2026-10", "due_on": "2026-11-05"}
    assert c.post(url, headers=admin, json=body).json() == {"added": 3}
    assert c.post(url, headers=admin, json={**body, "titles": ["sales bills", "Expense vouchers"]}).json() == {"added": 1}
    home = c.get(f"/api/portal/companies/{co['id']}/home", headers=clerk).json()
    oct_ = next(f for f in home["folders"] if f["name"] == "October 2026")
    inside = {f["name"]: f for f in home["folders"] if f["parent_id"] == oct_["id"]}
    assert set(inside) == {"Purchase bills", "Sales bills", "Bank statement", "Expense vouchers"}
    f = inside["Sales bills"]

    def req():
        return next(r for r in c.get(f"/api/portal/companies/{co['id']}/home", headers=clerk).json()["requests"] if r["id"] == f["request_id"])

    assert _send(c, clerk, f["id"], *[f"s{i}.pdf" for i in range(12)]).status_code == 200  # into the folder is as good as on the request
    assert req()["status"] == "received" and req()["file_count"] == 12 and len(req()["files"]) == 10 and req()["folder_id"] == f["id"]
    assert c.patch(f"/api/portal/folders/{f['id']}", headers=clerk, json={"name": "Mine"}).status_code == 409
    assert c.delete(f"/api/portal/folders/{f['id']}", headers=clerk).status_code == 409
    # accepting the request receives its files; what comes later is a new file, and the request stays complete
    c.patch(f"/api/portal-requests/{f['request_id']}", headers=admin, json={"status": "accepted"})
    assert {x["status"] for x in _files(c, clerk, f["id"])} == {"received"}
    assert _send(c, clerk, f["id"], "late.pdf").status_code == 200
    assert req()["status"] == "accepted" and [x["filename"] for x in _files(c, clerk, f["id"]) if x["status"] == "sent"] == ["late.pdf"]
    # a request that is withdrawn takes its empty folder with it
    c.delete(f"/api/portal-requests/{inside['Bank statement']['request_id']}", headers=admin)
    assert "Bank statement" not in _tree(c, clerk, co)
    rid = _ask(c, admin, co["id"], title="Salary sheet", period="2026-10", admin_only=True)
    assert "Salary sheet" not in _tree(c, clerk, co)
    assert c.delete(f"/api/portal-requests/{rid}", headers=admin).status_code == 200


def test_one_file_wanted_again(c, co, admin, clerk, boss):
    f = _tree(c, clerk, co)["Expense vouchers"]
    _send(c, clerk, f["id"], "ok.pdf", "blur.pdf")
    blur = next(x for x in _files(c, clerk, f["id"]) if x["filename"] == "blur.pdf")
    assert c.post(f"/api/portal-docs/{blur['id']}/again", headers=admin, json={"reply": " "}).status_code == 400
    assert c.post(f"/api/portal-docs/{blur['id']}/again", headers=admin, json={"reply": "Too dark to read"}).status_code == 200
    r = next(r for r in c.get(f"/api/portal/companies/{co['id']}/home", headers=clerk).json()["requests"] if r["id"] == f["request_id"])
    assert r["status"] == "open" and r["reply"] == "blur.pdf: Too dark to read" and _tree(c, clerk, co)["Expense vouchers"]["again"] == 1
    assert _send(c, boss, f["id"], "blur.pdf", replaces=99999).status_code == 404
    assert _send(c, boss, f["id"], "clear.pdf", replaces=blur["id"]).status_code == 200
    now = _files(c, clerk, f["id"])
    assert sorted(x["filename"] for x in now) == ["clear.pdf", "ok.pdf"] and {x["status"] for x in now} == {"sent"}
    ok = next(x for x in now if x["filename"] == "ok.pdf")
    assert c.delete(f"/api/portal/docs/{ok['id']}", headers=boss).status_code == 403  # another person's
    c.post(f"/api/clients/{co['id']}/portal/receive", headers=admin, json={"doc_ids": [ok["id"]]})
    assert c.delete(f"/api/portal/docs/{ok['id']}", headers=clerk).status_code == 403  # received


def test_inbox_zip_and_clearing(c, co, admin, clerk):
    from app.core.storage import storage

    a = _make(c, clerk, co, "To save")
    b = _make(c, clerk, co, "Inside", a)
    _send(c, clerk, a, "one.pdf")
    _send(c, clerk, a, "one.pdf", data=_pdf("another"))
    _send(c, clerk, b, "two.pdf")
    row = next(x for x in c.get("/api/portal-inbox", headers=admin).json() if x["folder_id"] == b)
    assert row["client"] == "Folder Co" and row["path"] == ["To save", "Inside"] and row["files"] == 1
    fs = _firm(c, admin, co, a)
    ids = [f["id"] for f in fs]
    assert len(ids) == 3 and sorted(f["path"] for f in fs) == [[], [], ["Inside"]]
    base = f"/api/clients/{co['id']}/portal"
    r = c.post(f"{base}/zip", headers=admin, json={"doc_ids": ids})
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["To save/Inside/two.pdf", "To save/one (2).pdf", "To save/one.pdf"] and z.read("To save/Inside/two.pdf") == _pdf("two.pdf")

    def clear():
        return c.post(f"{base}/clear", headers=admin, json={"doc_ids": ids}).json()["cleared"]

    assert clear() == 0  # neither saved nor received
    c.post(f"{base}/saved", headers=admin, json={"doc_ids": ids})
    assert clear() == 0  # saved, not received
    c.post(f"{base}/receive", headers=admin, json={"doc_ids": ids})
    space = c.get(f"{base}/folders", headers=admin).json()["space"]
    assert space["clearable_files"] == 3 and space["used"] > space["clearable"] > 0
    n = len([p for p in storage.root.rglob("*") if p.is_file()])
    assert clear() == 3
    assert len([p for p in storage.root.rglob("*") if p.is_file()]) == n - 3
    seen = _files(c, clerk, a)  # the client still sees that it was sent and received
    assert [(f["filename"], f["status"], f["cleared"]) for f in seen] == [("one.pdf", "received", True)] * 2
    assert not {"saved", "used_in"} & set(seen[0])  # the firm's own matter
    assert c.get(f"/api/portal/docs/{ids[0]}/file", headers=clerk).status_code == 404
    assert c.post(f"{base}/zip", headers=admin, json={"doc_ids": ids}).status_code == 400
    assert _send(c, clerk, b, "two.pdf").json()["same"] == 1


def test_files_go_into_bills_and_sales(c, co, admin, clerk):
    f = _make(c, clerk, co, "For the books")
    _send(c, clerk, f, "b1.pdf", "b2.pdf")
    _send(c, clerk, f, "note.txt", data=b"hello")
    ids = [x["id"] for x in _firm(c, admin, co, f)]
    url = f"/api/clients/{co['id']}/portal"
    body = {"doc_ids": ids, "org_id": co["org"], "to": "bills", "name": "Bills from Folder Co"}
    assert c.post(f"{url}/push", headers=admin, json={**body, "to": "gst"}).status_code == 400
    r = c.post(f"{url}/push", headers=admin, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["sent"] == 2 and [x["filename"] for x in out["left_out"]] == ["note.txt"]
    got = c.get(f"/api/bill-batches/{out['batch_id']}/review", headers=admin).json()
    assert got["batch"]["name"] == "Bills from Folder Co" and sorted(b["filename"] for b in got["bills"]) == ["b1.pdf", "b2.pdf"]
    assert c.get(f"/api/bills/{got['bills'][0]['id']}/file", headers=admin).content.startswith(PDF)
    now = {x["filename"]: x for x in _firm(c, admin, co, f)}
    assert now["b1.pdf"]["used_in"] == "bills" and now["b1.pdf"]["status"] == "received" and now["b1.pdf"]["clearable"]
    assert now["note.txt"]["status"] == "sent"
    assert c.post(f"{url}/push", headers=admin, json=body).status_code == 400  # not twice
    # deleting the batch deletes its copies, so the client's files are the only ones again
    one = got["bills"][0]
    _ready(c, admin, "bill", out["batch_id"])
    assert c.delete(f"/api/bills/{one['id']}", headers=admin).status_code == 200  # one bill alone
    now = {x["filename"]: x for x in _firm(c, admin, co, f)}
    assert not now[one["filename"]]["clearable"] and now["b2.pdf" if one["filename"] == "b1.pdf" else "b1.pdf"]["clearable"]
    assert c.delete(f"/api/bill-batches/{out['batch_id']}", headers=admin).status_code == 200
    now = {x["filename"]: x for x in _firm(c, admin, co, f)}
    assert now["b1.pdf"]["used_in"] is None and not now["b1.pdf"]["clearable"]
    r = c.post(f"{url}/push", headers=admin, json={**body, "to": "sales"}).json()
    assert r["sent"] == 2
    _ready(c, admin, "sales", r["batch_id"])


def test_firm_staff_need_access(c, co, admin, clerk):
    staff = _staff(c, "staff@sreshta.local")
    f = _make(c, clerk, co, "Staff check")
    _send(c, clerk, f, "s.pdf")
    did = _files(c, clerk, f)[0]["id"]
    url = f"/api/clients/{co['id']}/portal"
    assert "Folder Co" not in [x["client"] for x in c.get("/api/portal-inbox", headers=staff).json()]
    for path in ("folders", f"files?folder_id={f}", f"folders/{f}/preview"):
        assert c.get(f"{url}/{path}", headers=staff).status_code == 403
    for act in ("receive", "zip", "saved", "clear"):
        assert c.post(f"{url}/{act}", headers=staff, json={"doc_ids": [did]}).status_code == 403
    assert c.post(f"/api/portal-docs/{did}/again", headers=staff, json={"reply": "x"}).status_code == 403


def test_uploads_stop_before_the_disk_is_full(c, co, clerk, monkeypatch):
    f = _make(c, clerk, co, "Full")
    monkeypatch.setattr(folders, "KEEP_FREE", 10**18)
    assert _send(c, clerk, f, "x.pdf").status_code == 507


def test_older_encrypted_files_still_open():
    from app.core.crypto import AESGCM, _fernet, _key, decrypt_bytes, encrypt_bytes

    assert decrypt_bytes(_fernet().encrypt(PDF)) == PDF and decrypt_bytes(encrypt_bytes(PDF)) == PDF
    assert len(encrypt_bytes(PDF)) == len(PDF) + 32
    other = b"MAG1" + bytes(12) + AESGCM(_key("another key")).encrypt(bytes(12), PDF, None)
    assert decrypt_bytes(other, "another key") == PDF  # moving to a new key
    broken = bytearray(encrypt_bytes(PDF))
    broken[-1] ^= 1
    with pytest.raises(ValueError):
        decrypt_bytes(bytes(broken))


def test_a_client_with_folders_can_be_deleted(c, co, admin):
    r = c.post(f"/api/admin/clients/{co['id']}/delete", headers=admin, json={"confirm_name": "Folder Co"})
    assert r.status_code == 200, r.text
