"""Replies to notices: what comes from the tracker, what an AI may see, and how its answer becomes an approved reply."""

import base64
import io
import time

import pytest
from fastapi.testclient import TestClient

from app.drafting import cite, doc
from app.drafting.mask import Known, Masker, restore
from app.main import app
from test_portal import _h, _staff

NOTICE = [
    "Reference No. ZD2912260001234", "To", "GSTIN: 29DRAFT1234F1Z5", "Name: DRAFTING ALPHA PRIVATE LIMITED",
    "Address: No.12, 4th Cross, Peenya Industrial Area, Bengaluru, Karnataka - 560058", "Attn: Shri Ravi Kumar Shetty, mobile 98450 12345",
    "Under section 61 of the CGST Act, 2017 the difference of Rs. 2,14,000 between GSTR-1 and GSTR-3B for 2024-25 is to be explained.",
    "Drafting  Alpha Pvt. Ltd. is asked to reply by 17-01-2027.", "Anita Rao", "Superintendent of Central Tax, Range II",
]
SECRET = ["DRAFT1234", "DRAFTING ALPHA", "Drafting  Alpha", "Peenya", "560058", "Ravi", "Shetty", "98450", "ZD29", "Anita"]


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
def key(c, admin):
    return _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])


@pytest.fixture(scope="module")
def co(c, admin):
    return c.post("/api/admin/clients", headers=admin, json={"name": "Drafting Alpha Pvt Ltd", "gstin": "29DRAFT1234F1Z5"}).json()["id"]


def make_pdf(lines):
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    p = canvas.Canvas(b)
    for i, x in enumerate(lines):
        p.drawString(40, 800 - 20 * i, x)
    p.save()
    return b.getvalue()


def rows(files=((71, "Notice", "ASMT-10 Drafting Alpha.pdf"),), nid=700, status="open_reply_pending", pan="DRAFT1234F", tid=7001):
    return {"clients": [{"id": tid, "pan": pan, "known": {"name": "Drafting Alpha Private Limited", "address": "No. 12, 4th Cross, Peenya Industrial Area, Bengaluru - 560058",
                                                          "person": "Ravi Kumar Shetty", "mobile": "9845012345"},
                         "notices": [{"id": nid, "act": "CGST Act, 2017", "name": "Scrutiny of Returns – ASMT-10 (u/s 61)", "number": "ZD2912260001234", "dated": "2026-12-18",
                                      "due_on": "2027-01-17", "period": "2024-25", "authority": "Superintendent, Range II", "amount": 214000, "status": status,
                                      "handler": "Priya", "files": [{"id": i, "label": lb, "filename": f} for i, lb, f in files]}]}]}


def push(c, key, body=None):
    r = c.put("/api/tracker/notices", headers=key, json=body or rows())
    assert r.status_code == 200, r.text
    return r.json()


def wait(c, h, did):
    for _ in range(100):
        d = c.get(f"/api/drafting/drafts/{did}", headers=h).json()
        if all(f["state"] != "reading" for f in d["files"]):
            return d
        time.sleep(0.1)
    raise AssertionError("still reading")


@pytest.fixture(scope="module")
def did(c, admin, key, co):
    got = push(c, key)
    assert got["matched"] == {"7001": {"id": co, "name": "Drafting Alpha Pvt Ltd"}} and got["want"] == [{"notice_id": 700, "file_id": 71}]
    r = c.put("/api/tracker/notices/700/files/71", headers=key, json={"label": "Notice", "filename": "ASMT-10 Drafting Alpha.pdf", "data": base64.b64encode(make_pdf(NOTICE)).decode()})
    assert r.status_code == 200, r.text
    assert push(c, key)["want"] == []
    n = c.get(f"/api/drafting/notices?client_id={co}", headers=admin).json()["notices"][0]
    assert (n["area"], n["files"], n["draft"]) == ("gst", 1, None)
    d = c.post(f"/api/drafting/notices/{n['id']}/start", headers=admin).json()["id"]
    assert c.post(f"/api/drafting/notices/{n['id']}/start", headers=admin).json()["id"] == d
    assert c.get("/api/drafting/find?notice=700", headers=admin).json() == {"client_id": co, "notice_id": n["id"], "draft_id": d}
    return d


def test_an_unknown_client_is_never_added(c, admin, key):
    before = len(c.get("/api/admin/clients", headers=admin).json())
    assert push(c, key, rows(pan="NOONE1234F", tid=7009, nid=799))["matched"] == {}
    assert len(c.get("/api/admin/clients", headers=admin).json()) == before
    assert c.get("/api/drafting/find?notice=799", headers=admin).status_code == 404
    push(c, key)


def test_the_clean_copy_has_no_private_detail(c, admin, did):
    d = wait(c, admin, did)
    assert d["files"][0]["picked"] and d["files"][0]["state"] == "ready"
    c.put(f"/api/drafting/drafts/{did}", headers=admin, json={"facts": "Ravi Kumar Shetty says two invoices of March went in April. Secret Buyer took them."})
    p = c.get(f"/api/drafting/drafts/{did}/pack", headers=admin).json()
    out = p["instructions"] + p["papers"]
    assert not [s for s in SECRET if s.lower() in out.lower()], out
    for keep in ("2,14,000", "2024-25", "section 61", "17-01-2027", "[CLIENT]", "Form ASMT-11", "GSTR-3B"):
        assert keep in out
    assert "Secret Buyer" in out and not p["cleared"]
    c.put(f"/api/drafting/drafts/{did}/words", headers=admin, json={"hide": ["secret  buyer"], "show": []})
    q = c.get(f"/api/drafting/drafts/{did}/pack", headers=admin).json()
    assert "Secret Buyer" not in q["papers"] and "[PRIVATE-1]" in q["papers"]
    assert {x["code"]: x["value"] for x in p["codes"]}.items() <= {x["code"]: x["value"] for x in q["codes"]}.items()   # codes keep their meaning
    assert c.post(f"/api/drafting/drafts/{did}/cleared", headers=admin, json={"hash": p["hash"]}).status_code == 409
    assert c.post(f"/api/drafting/drafts/{did}/cleared", headers=admin, json={"hash": q["hash"]}).status_code == 200
    assert c.get(f"/api/drafting/drafts/{did}/pack", headers=admin).json()["cleared"]
    c.put(f"/api/drafting/drafts/{did}/words", headers=admin, json={"hide": [], "show": ["Anita Rao"]})
    assert "Anita Rao" in c.get(f"/api/drafting/drafts/{did}/pack", headers=admin).json()["papers"]


ANSWER = """Here is the draft.

## Points raised
1. Difference of Rs. 2,14,000 between GSTR-1 and GSTR-3B, 2024-25

## Documents needed
- March 2025 invoices
- Ledger of [CLIENT]

## Reply
To
The Superintendent, Range II

**Subject: Reply to notice [NOTICE-NO-1]**

We, \\[Client\\], GSTIN [GSTIN-1], refer to your notice under section 61 of the CGST Act, 2017. See [GSTIN-9].

| Particulars | Tax |
|---|---:|
| As per GSTR-3B | 15,15,600 |

We rely on Suncraft Energy Private Limited vs Assistant Commissioner. The date is to be confirmed.
<script>alert(1)</script>

## Sections and judgments
- Section 61, CGST Act
"""


def test_the_answer_comes_back_with_the_details(c, admin, staff, key, did):
    url = f"/api/drafting/drafts/{did}"
    assert c.post(f"{url}/answer", headers=admin, json={"text": "too short"}).status_code == 400
    assert c.post(f"{url}/answer", headers=admin, json={"text": ANSWER}).status_code == 200
    assert c.post(f"{url}/answer", headers=admin, json={"text": ANSWER}).status_code == 409
    d = c.get(url, headers=admin).json()
    assert "We, Drafting Alpha Pvt Ltd, GSTIN 29DRAFT1234F1Z5" in d["body"] and "ZD2912260001234" in d["body"]
    assert "<script" not in d["body"] and "<th>Particulars</th>" in d["body"] and "Here is the draft" not in d["body"]
    assert [x["title"] for x in d["needed"]] == ["March 2025 invoices", "Ledger of Drafting Alpha Pvt Ltd"] and len(d["points"]) == 1
    assert any("[GSTIN-9]" in w for w in d["warnings"]) and set(d["gaps"]) == {"[GSTIN-9]", "to be confirmed"}
    checks = {x["label"]: x for x in d["checks"]}
    assert checks["Section 61, CGST Act, 2017"]["in_notice"] and "Suncraft Energy Private Limited vs Assistant Commissioner" in checks
    # approval waits for the checks and the gaps, and only a partner or admin may give it
    assert c.post(f"{url}/send", headers=admin).status_code == 200
    ok = {"rev": d["rev"]}
    assert "Not checked yet" in c.post(f"{url}/approve", headers=admin, json=ok).json()["detail"]
    for x in d["checks"]:
        assert c.post(f"{url}/check", headers=admin, json={"key": x["key"], "on": True}).status_code == 200
    assert "still has" in c.post(f"{url}/approve", headers=admin, json=ok).json()["detail"]
    html = d["body"].replace(" See [GSTIN-9].", "").replace(" The date is to be confirmed.", "") + '<p onclick="x()">Yours <img src=x onerror=alert(1)>faithfully</p>'
    assert c.put(f"{url}/body", headers=admin, json={"html": html, "rev": 99}).status_code == 409
    r = c.put(f"{url}/body", headers=admin, json={"html": html, "rev": d["rev"]}).json()
    assert r["gaps"] == [] and all(x["checked_by"] for x in r["checks"])
    assert c.get(url, headers=admin).json()["body"].endswith("<p>Yours faithfully</p>")
    assert c.post(f"{url}/back", headers=admin, json={"note": "Add the prayer"}).status_code == 200
    assert c.get(url, headers=admin).json()["note"] == "Add the prayer"
    assert c.get("/api/tracker/notices/700/reply", headers=key).status_code == 404
    assert c.post(f"{url}/approve", headers=admin, json=ok).status_code == 409  # not what was read
    assert c.post(f"{url}/approve", headers=admin, json={"rev": r["rev"]}).status_code == 200
    assert c.put(f"{url}/body", headers=admin, json={"html": "<p>x</p>", "rev": r["rev"]}).status_code == 409
    assert c.get("/api/tracker/state", headers=key).json()["drafts"] == [{"notice_id": 700, "status": "approved", "approval": 1}]
    from pypdf import PdfReader

    pdf = c.get("/api/tracker/notices/700/reply", headers=key).content
    assert "Drafting Alpha Pvt Ltd" in PdfReader(io.BytesIO(pdf)).pages[0].extract_text().replace("\n", " ")
    from docx import Document

    w = Document(io.BytesIO(c.get(f"{url}/word", headers=admin).content))
    assert w.tables[0].cell(1, 1).text == "15,15,600" and any("Yours faithfully" in p.text for p in w.paragraphs)
    assert c.post(f"{url}/reopen", headers=admin).status_code == 200
    assert c.get("/api/tracker/notices/700/reply", headers=key).status_code == 404


def test_who_may_see_it(c, staff, key, did, co):
    for m, p in (("GET", ""), ("GET", "/pack"), ("GET", "/word"), ("POST", "/send"), ("POST", "/reopen")):
        assert c.request(m, f"/api/drafting/drafts/{did}{p}", headers=staff).status_code in (403, 404), p
    assert c.get(f"/api/drafting/notices?client_id={co}", headers=staff).status_code in (403, 404)
    assert c.get(f"/api/drafting/drafts/{did}", headers=key).status_code == 401


def test_files_and_asking_the_client(c, admin, did, co):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["Supplier name", "GSTIN", "Tax"])
    wb.active.append(["Bright Steel Traders", "29ABCDE9999K1Z2", 4500.5])
    b = io.BytesIO()
    wb.save(b)
    url = f"/api/drafting/drafts/{did}"
    assert c.post(f"{url}/upload", headers=admin, files=[("uploads", ("Bright Steel.xlsx", b.getvalue()))]).status_code == 200
    d = wait(c, admin, did)
    f = next(x for x in d["files"] if x["name"] == "Bright Steel.xlsx")
    p = c.get(f"{url}/pack", headers=admin).json()
    assert "Bright" not in p["papers"] and "29ABCDE9999K1Z2" not in p["papers"] and "4500.5" in p["papers"] and "[PARTY-" in p["papers"]
    c.post(f"{url}/pick", headers=admin, json={"source": f["source"], "on": False})
    assert "4500.5" not in c.get(f"{url}/pack", headers=admin).json()["papers"]
    assert c.delete(f"{url}/files/{f['id']}", headers=admin).status_code == 200
    assert c.post(f"{url}/pick", headers=admin, json={"source": "client:999999", "on": True}).status_code == 404
    assert c.post(f"{url}/ask", headers=admin, json={"titles": ["March 2025 invoices"]}).json() == {"asked": 1}
    assert [x["asked"] for x in c.get(url, headers=admin).json()["needed"]] == [True, False]


def test_the_apps_own_reports_are_hidden_too(c, admin, did, co):
    """Returns vs books and the ITC review can be ticked, and their suppliers become codes."""
    from sqlalchemy import select

    from app.audit import recon
    from app.core.db import engine, session_factory, set_tenant
    from app.models import Client, Org, ReturnFile, ReturnReco, User
    from test_itc_review import two

    engine()
    db = session_factory()()
    set_tenant(db, None, True)
    firm = db.get(Client, co).firm_id
    uid = db.scalar(select(User.id).where(User.email == "admin@sreshta.local"))
    org = Org(firm_id=firm, client_id=co, name="Drafting Alpha books")
    db.add(org)
    db.flush()
    bill = {**two("29AAACB7777B1Z2", "KST/881", "2024-06-03", 180), "party": "Kaveri Steel Tubes"}
    rec = ReturnReco(firm_id=firm, client_id=co, org_id=org.id, fy="2024-25", status="running", created_by=uid, stats={"source": "upload"})
    db.add_all([rec, ReturnFile(firm_id=firm, client_id=co, org_id=org.id, kind="GSTR2B", period="2024-06", fy="2024-25", source="json",
                                filename="2b.json", data={"tables": {}, "docs": [bill]}, uploaded_by=uid)])
    db.flush()
    recon.run(db, rec, lambda *a: None)
    rec.status = "ready"
    db.commit()
    db.close()
    url = f"/api/drafting/drafts/{did}"
    mine = [f["source"] for f in c.get(url, headers=admin).json()["files"] if f["source"].split(":")[0] in ("reco", "itc")]
    assert [s.split(":")[0] for s in mine] == ["reco", "itc"]
    for s in mine:
        assert c.post(f"{url}/pick", headers=admin, json={"source": s, "on": True}).status_code == 200
    d = wait(c, admin, did)
    assert all(f["state"] == "ready" for f in d["files"] if f["source"] in mine)
    p = c.get(f"{url}/pack", headers=admin).json()["papers"]
    assert "KST/881" in p and "Kaveri" not in p and "29AAACB7777B1Z2" not in p and "DRAFT1234" not in p
    for s in mine:
        c.post(f"{url}/pick", headers=admin, json={"source": s, "on": False})


def test_a_notice_removed_in_the_tracker(c, admin, key, did, co):
    push(c, key, {"clients": []})
    assert c.get(f"/api/drafting/notices?client_id={co}", headers=admin).json()["notices"] == []
    d = c.get(f"/api/drafting/drafts/{did}", headers=admin).json()
    assert d["notice"] is None and d["body"] and any(f["picked"] and f["source"].startswith("tracker:") for f in d["files"])  # the reply and its files stay
    assert c.get(f"/api/drafting/drafts/{did}/pack", headers=admin).status_code == 200
    push(c, key)
    assert c.get(f"/api/drafting/drafts/{did}", headers=admin).json()["notice"]


def test_masking_by_shape():
    m = Masker(Known(client=["Sample Foods LLP"], ids=[("PAN", "AAGCS1234F")]))
    out = m.text("SAMPLE FOODS L.L.P, PAN AAGC51234F. A/c No: 123456789012 IFSC HDFC0001234. M/s Omkar & Sons. Aadhaar 2345 6789 0123. TAN BLRS12345A. "
                 "CIN U15400KA2010PTC052345. mail a.b@c.co.in. Paid 1,00,000 and 9876543210.50 on 12/04/2025 for AY 2024-25. S/o Mahesh Gowda. Form DRC-01A")
    for x in ("SAMPLE", "AAGC", "1234567", "HDFC", "Omkar", "2345", "BLRS", "U15400", "a.b@", "Mahesh"):
        assert x not in out, out
    for x in ("1,00,000", "9876543210.50", "12/04/2025", "AY 2024-25", "DRC-01A"):
        assert x in out, out


def test_codes_changed_by_the_ai_are_still_known():
    codes = {"[CLIENT]": {"kind": "CLIENT", "value": "A & B Ltd"}, "[NOTICE-NO-1]": {"kind": "NOTICE-NO", "value": "ZD1"}}
    out, seen, strange = restore("\\[CLIENT\\] [Notice No 1] [ client ] [PAN-4] [2023] 5 SCC", codes)
    assert out == "A & B Ltd ZD1 A & B Ltd [PAN-4] [2023] 5 SCC" and seen == set(codes) and strange == ["[PAN-4]"]


def test_citations():
    got = {x["label"] for x in cite.find("As per section 16(2)(c) of the CGST Act, 2017 and Section 16(2)(c), rule 36(4) and Circular No. 183/15/2022-GST. In D.Y. Beathel Enterprises v. State Tax Officer. Sections 73 and 74 apply to 2 cases of 100.")}
    assert got == {"Section 16(2)(c), CGST Act, 2017", "Rule 36(4)", "Circular 183/15/2022-GST", "D.Y. Beathel Enterprises vs State Tax Officer", "Section 73", "Section 74"}


def test_pasted_pages_are_cut_down():
    out = doc.clean('<div><h2 style="x">Head</h2><p>One<b> two</b><a href="javascript:x">three</a></p><ul><li><p>A</p></li><li>B<ul><li>C</li></ul></li></ul>'
                    "<table><thead><tr><th>N</th></tr></thead><tbody><tr><td>1 &lt; 2</td></tr></tbody></table><style>p{}</style>tail</div>")
    assert out == ("<h3>Head</h3><p>One<b> two</b>three</p><ul><li>A</li><li>B</li><li>C</li></ul>"
                   "<table><tbody><tr><th>N</th></tr><tr><td>1 &lt; 2</td></tr></tbody></table><p>tail</p>")
    assert doc.clean(out) == out
