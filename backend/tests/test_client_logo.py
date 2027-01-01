"""One logo for each client: kept under Clients, printed on its payslips and letters."""

import io

from docx import Document
from PIL import Image
from pypdf import PdfReader

from app.core import logo
from app.core.db import session_factory, set_tenant
from app.drafting import doc
from app.models import Client, Registration, RegItem
from tests.test_tally import c, login  # noqa: F401


def _png(colour="red", size=(400, 200), back="white"):
    im = Image.new("RGB", size, back)
    im.paste(Image.new("RGB", (size[0] // 2, size[1] // 2), colour), (size[0] // 4, size[1] // 4))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def _pictures(data):
    return [i for p in PdfReader(io.BytesIO(data)).pages for i in p.images]


def _in_word(data):
    return len(Document(io.BytesIO(data)).inline_shapes)


def test_logo_from_clients_to_letters_and_payslips(c, monkeypatch):  # noqa: F811
    h, staff = login(c, "admin@sreshta.local"), login(c, "staff@sreshta.local")
    cid = c.post("/api/admin/clients", headers=h, json={"name": "Logo Co"}).json()["id"]
    url, pay = f"/api/admin/clients/{cid}/logo", f"/api/payroll/clients/{cid}"
    send = lambda data, name="Logo.PNG", who=h: c.post(url, headers=who, files={"file": (name, data)})  # noqa: E731
    assert send(_png(), who=staff).status_code == 403 and c.get(url, headers=h).status_code == 404
    assert send(b"%PDF-1.4", "a.pdf").status_code == 400 and send(b"\x89PNG\r\n\x1a\nxx").status_code == 400 and send(_png("white")).status_code == 400
    # without a logo everything is as before
    head = {"signatory": "A", "signatory_post": "Director", "hours": "9 to 6", "city": "Bengaluru"}
    assert c.put(f"{pay}/letters-wording/head", headers=h, json=head).status_code == 200
    lid = c.post(f"{pay}/letters", headers=h, json={"kind": "offer"}).json()["id"]
    letter = f"/api/payroll/letters/{lid}"
    assert _pictures(c.get(f"{letter}/file.pdf", headers=h).content) == [] and c.get(letter, headers=h).json()["logo"] is None
    assert send(_png()).status_code == 200
    kept = Image.open(io.BytesIO(c.get(url, headers=h).content))
    assert kept.size == (200, 100)  # the empty edge is gone
    assert next(x for x in c.get("/api/admin/clients", headers=h).json() if x["id"] == cid)["has_logo"]
    assert len(_pictures(c.get(f"{letter}/file.pdf", headers=h).content)) == 1 and _in_word(c.get(f"{letter}/file.docx", headers=h).content) == 1
    # its own printed letter paper has the logo already
    c.put(f"{pay}/letters-wording/head", headers=h, json={**head, "printed": True})
    assert _pictures(c.get(f"{letter}/file.pdf", headers=h).content) == []
    c.put(f"{pay}/letters-wording/head", headers=h, json=head)
    # a letter that was given keeps its logo; a new one has the new logo or none
    typed = {"name": "N", "date": "2027-01-01", "designation": "Clerk", "job": "Regular", "place": "B", "reports_to": "R", "joined": "2027-02-01", "probation": "6", "accept_by": "2027-01-10"}
    assert c.put(letter, headers=h, json={"text": typed, "parts": [{"kind": "basic", "name": "Basic", "amount": 20000}]}).status_code == 200
    assert c.post(f"{letter}/given", headers=h).status_code == 200
    assert c.delete(url, headers=h).status_code == 200 and c.get(url, headers=h).status_code == 404
    assert len(_pictures(c.get(f"{letter}/file.pdf", headers=h).content)) == 1 and c.get(letter, headers=h).json()["logo"].startswith("data:image/png")
    # payslips of an approved month
    assert send(_png("blue")).status_code == 200
    c.put(f"{pay}/settings", headers=h, json={"name": "Logo Co", "address": "Bengaluru", "state": "Karnataka"})
    assert c.post(f"{pay}/employees", headers=h, json={"code": "1", "name": "E", "state": "Karnataka", "joined": "2026-04-01", "salary": {"starts": "2026-04-01", "parts": [{"kind": "basic", "name": "Basic", "amount": 20000}]}}).status_code == 200
    net = c.get(f"{pay}/months/2026-12", headers=h).json()["totals"]["net"]
    mid = c.post(f"{pay}/months/2026-12/approve", headers=h, json={"net": net}).json()["id"]
    assert len(_pictures(c.get(f"/api/payroll/months/{mid}/file/payslips", headers=h).content)) == 1
    # their own Word file has it where {Logo} stands
    d = Document()
    d.sections[0].header.paragraphs[0].text = "{Logo}"
    d.add_paragraph("Dear {Name} [Company logo]")
    b = io.BytesIO()
    d.save(b)
    t = f"{pay}/letters-template/offer"
    assert {m["meaning"] for m in c.post(t, headers=h, files={"file": ("t.docx", b.getvalue())}).json()["file"]["marks"]} == {"logo", "name"}
    c.put(t, headers=h, json={"on": True})
    lid = c.post(f"{pay}/letters", headers=h, json={"kind": "offer"}).json()["id"]
    got = Document(io.BytesIO(c.get(f"/api/payroll/letters/{lid}/file.docx", headers=h).content))
    assert len(got.inline_shapes) == 1 and len(got.sections[0].header._element.xpath(".//pic:pic")) == 1 and "{" not in got.sections[0].header.paragraphs[0].text
    # the letters of a GST registration: the client's own have it, the consent of the premises' owner doesn't
    from app.api import registration
    monkeypatch.setattr(registration.service, "letter", lambda *a: {"html": "<p>Text</p>"})
    with session_factory()() as db:
        set_tenant(db, None, True)
        r = Registration(client_id=cid)
        for paper, n in (("authority", 1), ("noc", 0)):
            assert len(_pictures(registration.letter_file(db, r, RegItem(name="Letter, signed", paper=paper), "pdf").body)) == n
        # a missing file never stops a letter
        x = db.get(Client, cid)
        logo.files.remove([x.logo_key])
        assert logo.of(x) is None
    assert doc.pdf([doc.Block("p", "x")], "x", logo=None)
