"""Payroll > Letters: the wording, what is missing, giving a letter, and what it changes in Payroll."""

import io

import pytest
from docx import Document
from sqlalchemy import text

from app.core.db import session_factory, set_tenant
from tests.test_payroll import level
from tests.test_tally import c, login  # noqa: F401  (c is the module's client fixture)

HEAD = {"signatory": "Mr <Rao>", "signatory_post": "Director", "hours": "9:30 am to 6:00 pm, Monday to Saturday", "weekly_off": "Sunday", "pay_day": "7th", "retire": "58", "city": "Bengaluru", "prefix": "LC/HR", "contact": "hr@lc.test"}
BASIC = [{"kind": "basic", "name": "Basic", "amount": 15000}, {"kind": "hra", "name": "House rent allowance", "amount": 10000}]
MORE = [{"kind": "basic", "name": "Basic", "amount": 20000}, {"kind": "hra", "name": "House rent allowance", "amount": 12000}]


@pytest.fixture(scope="module")
def w(c):  # noqa: F811
    admin = login(c, "admin@sreshta.local")
    cid = c.post("/api/admin/clients", headers=admin, json={"name": "Letter Co", "gstin": "29AABCL7777A1Z5"}).json()["id"]
    uid = c.post("/api/admin/users", headers=admin, json={"name": "Lena", "email": "lena@pay.test", "password": "Something-1234"}).json()["id"]
    assert c.put(f"/api/admin/users/{uid}/grants", headers=admin, json={"client_id": cid, "permissions": ["reco:view", "reco:prepare"]}).status_code == 200
    h = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": "lena@pay.test", "password": "Something-1234"}).json()["token"]}
    return {"admin": admin, "cid": cid, "uid": uid, "h": h, "base": f"/api/payroll/clients/{cid}"}


def words(html):
    return " ".join(html.replace("<b>", "").replace("</b>", "").split())


def test_letters_need_the_payroll_permission(c, w):  # noqa: F811
    assert c.get(f"{w['base']}/letters", headers=w["h"]).status_code == 403
    assert c.post(f"{w['base']}/letters", headers=w["h"], json={"kind": "offer"}).status_code == 403
    level(c, w, "prepare")
    assert c.get(f"{w['base']}/letters", headers=w["h"]).json() == {"letters": [], "people": [], "lacking": []}


def test_offer_to_employee_to_appointment(c, w):  # noqa: F811
    h, base = w["h"], w["base"]
    lid = c.post(f"{base}/letters", headers=h, json={"kind": "offer"}).json()["id"]
    url = f"/api/payroll/letters/{lid}"
    one = c.get(url, headers=h).json()
    assert one["ref"] == "HR/001" and "Name of the person" in one["missing"] and "Who signs (under Wording of the letters)" in one["missing"]
    assert c.post(f"{url}/given", headers=h).status_code == 409
    typed = {"name": "Anil <S>", "address": "12, First Road\nBengaluru", "date": "2026-12-31", "designation": "Sales executive", "job": "Regular", "place": "Bengaluru shop", "reports_to": "Sunil, Store manager",
             "joined": "2027-01-04", "probation": "6", "accept_by": "2027-01-02"}
    assert c.put(url, headers=h, json={"text": {**typed, "joined": "soon"}}).status_code == 400
    assert c.put(url, headers=h, json={"text": {**typed, "job": "Forever"}}).status_code == 400
    assert c.put(url, headers=h, json={"text": typed, "parts": BASIC}).status_code == 200
    assert c.put(f"{base}/letters-wording/head", headers=h, json=HEAD).status_code == 200
    one = c.get(url, headers=h).json()
    assert one["missing"] == [] and one["ref"] == "LC/HR/001" and one["name"] == "Anil <S>"
    assert "Anil &lt;S&gt;" in one["html"] and "<S>" not in one["html"] and "Mr &lt;Rao&gt;" in one["html"]
    assert "₹25,000 a month, ₹3,00,000 a year" in one["html"] and "return it by 02-Jan-2027" in words(one["html"])
    # a fixed term asks for its last day, shown before it is saved
    p = c.post(f"{url}/preview", headers=h, json={"text": {**typed, "job": "Fixed term"}, "parts": BASIC}).json()
    assert p["missing"] == ["Last day of the fixed term"]
    assert c.post(f"{url}/employee", headers=h, json={"code": "L1", "state": "Karnataka"}).status_code == 409
    assert c.post(f"{url}/given", headers=h).status_code == 200
    assert c.put(url, headers=h, json={"text": typed, "parts": BASIC}).status_code == 409 and c.delete(url, headers=h).status_code == 409
    # the words stay as given, whatever changes later
    before = c.get(url, headers=h).json()
    assert c.put(f"{base}/letters-wording/head", headers=h, json={**HEAD, "signatory": "Someone else", "prefix": "X"}).status_code == 200
    after = c.get(url, headers=h).json()
    assert after["html"] == before["html"] and after["ref"] == "LC/HR/001"
    c.put(f"{base}/letters-wording/head", headers=h, json=HEAD)
    assert c.post(f"{url}/reopen", headers=h).status_code == 200 and c.post(f"{url}/given", headers=h).status_code == 200
    assert c.post(f"{url}/answer", headers=h, json={"accepted": False}).status_code == 200
    assert c.post(f"{url}/employee", headers=h, json={"code": "L1", "state": "Karnataka"}).status_code == 409
    assert c.post(f"{url}/answer", headers=h, json={"accepted": True}).status_code == 200
    eid = c.post(f"{url}/employee", headers=h, json={"code": "L1", "state": "Karnataka"}).json()["id"]
    assert c.post(f"{url}/employee", headers=h, json={"code": "L2", "state": "Karnataka"}).status_code == 409
    e = c.get(f"/api/payroll/employees/{eid}", headers=h).json()
    assert (e["name"], e["designation"], e["joined"], e["salaries"][0]["parts"]) == ("Anil <S>", "Sales executive", "2027-01-04", BASIC)
    w["eid"] = eid
    # the appointment letter takes the person from Payroll and the rest from the offer
    assert [x["code"] for x in c.get(f"{base}/letters", headers=h).json()["lacking"]] == ["L1"]
    aid = c.post(f"{base}/letters", headers=h, json={"kind": "appointment", "employee_id": eid}).json()["id"]
    assert c.post(f"{base}/letters", headers=h, json={"kind": "appointment", "employee_id": eid}).json()["id"] == aid  # one draft at a time
    a = f"/api/payroll/letters/{aid}"
    one = c.get(a, headers=h).json()
    assert one["data"]["place"] == "Bengaluru shop" and one["data"]["offer_date"] == "2026-12-31"
    assert set(one["missing"]) == {"Father's or mother's name", "Category of skill", "Main duties", "Date of birth (under Employees)"}
    body = {k: e[k] for k in ("code", "name", "state", "joined", "designation")} | {"dob": "1998-03-14", "gender": "M", "uan": "100000000009"}
    assert c.put(f"/api/payroll/employees/{eid}", headers=h, json=body).status_code == 200
    text_ = {k: v for k, v in one["data"].items()} | {"parent": "Ramesh S", "skill": "Skilled", "duties": "Sell to shops"}
    assert c.put(a, headers=h, json={"text": text_}).status_code == 200
    one = c.get(a, headers=h).json()
    assert one["missing"] == [] and "100000000009" in one["html"] and "To be allotted" in one["html"]  # ESI applies on wages of 15,000 and has no number yet
    assert c.post(f"{a}/given", headers=h).status_code == 200
    assert c.get(f"{base}/letters", headers=h).json()["lacking"] == []
    assert c.delete(f"/api/payroll/employees/{eid}", headers=h).status_code == 409
    with session_factory()() as db:  # the UAN is not readable in the database
        set_tenant(db, None, True)
        assert "100000000009" not in db.execute(text("select data::text || content from pay_letters where id = :i"), {"i": aid}).scalar()
    # files, and the signed copy
    assert c.get(f"{a}/file.pdf", headers=h).content[:4] == b"%PDF"
    d = Document(io.BytesIO(c.get(f"{a}/file.docx", headers=h).content))
    assert d.paragraphs[0].text == "Letter Co" and any("Subject: Appointment as Sales executive" in p.text for p in d.paragraphs)
    assert c.get(f"{a}/signed", headers=h).status_code == 404
    assert c.post(f"{a}/signed", headers=h, files={"file": ("x.exe", b"MZ")}).status_code == 400
    assert c.post(f"{a}/signed", headers=h, files={"file": ("signed.pdf", b"%PDF-1.4 x")}).status_code == 200
    assert c.get(f"{a}/signed", headers=h).content == b"%PDF-1.4 x" and c.post(f"{a}/reopen", headers=h).status_code == 409


def test_promotion_changes_payroll_from_its_date(c, w):  # noqa: F811
    h, base = w["h"], w["base"]
    new = {"code": "L5", "name": "Kiran", "state": "Karnataka", "joined": "2025-06-01", "designation": "Clerk", "salary": {"starts": "2025-06-01", "parts": BASIC}}
    eid = c.post(f"{base}/employees", headers=h, json=new).json()["id"]
    lid = c.post(f"{base}/letters", headers=h, json={"kind": "promotion", "employee_id": eid}).json()["id"]
    url = f"/api/payroll/letters/{lid}"
    typed = {"date": "2026-10-05", "new_designation": "Manager", "from": "2026-11-01", "reason": "You served well."}
    assert c.put(url, headers=h, json={"text": typed, "parts": MORE}).status_code == 200
    one = c.get(url, headers=h).json()
    assert one["missing"] == [] and "₹25,000 a month" in one["html"] and "₹32,000 a month" in one["html"] and "3,84,000" in one["html"]
    assert c.post(f"{url}/given", headers=h).json() == {"ok": True, "say": ""}
    e = c.get(f"/api/payroll/employees/{eid}", headers=h).json()
    assert e["designation"] == "Manager" and [(s["from"], s["parts"]) for s in e["salaries"]] == [("2025-06-01", BASIC), ("2026-11-01", MORE)]
    got = lambda m: next(r for r in c.get(f"{base}/months/{m}", headers=h).json()["rows"] if r["employee_id"] == eid)  # noqa: E731
    assert (got("2026-10")["person"]["designation"], got("2026-10")["gross"]) == ("Clerk", 25000)  # the old post till the promotion
    assert (got("2026-11")["person"]["designation"], got("2026-11")["gross"]) == ("Manager", 32000)
    assert c.put(f"/api/payroll/employees/{eid}", headers=h, json={k: v for k, v in new.items() if k != "salary"} | {"designation": "Manager", "mobile": "1"}).status_code == 200
    assert got("2026-10")["person"]["designation"] == "Clerk"
    assert c.post(f"{url}/reopen", headers=h).status_code == 409
    # an earlier date than a salary already there is refused, and nothing changes
    l2 = c.post(f"{base}/letters", headers=h, json={"kind": "promotion", "employee_id": eid}).json()["id"]
    u2 = f"/api/payroll/letters/{l2}"
    assert c.put(u2, headers=h, json={"text": {**typed, "from": "2026-08-01"}, "parts": MORE}).status_code == 200
    assert "later date" in c.post(f"{u2}/given", headers=h).json()["detail"]
    assert c.put(u2, headers=h, json={"text": {**typed, "from": "2026-08-01"}, "parts": MORE, "change_pay": False}).status_code == 200
    assert c.post(f"{u2}/given", headers=h).status_code == 200
    assert len(c.get(f"/api/payroll/employees/{eid}", headers=h).json()["salaries"]) == 2


def test_wording_of_a_company(c, w):  # noqa: F811
    h, base = w["h"], w["base"]
    v = c.get(f"{base}/letters-wording", headers=h).json()
    t = v["appointment"]
    put = lambda terms, **kw: c.put(f"{base}/letters-wording/appointment", headers=h, json={"opening": t["opening"], "closing": t["closing"], "terms": terms, **kw})  # noqa: E731
    assert "needed by law" in put([x for x in t["terms"] if x["key"] != "maternity"]).json()["detail"]
    assert "{salary}" in put(t["terms"], opening="We pay {salary}").json()["detail"]
    terms = [{**x, "text": "You report to {reports_to} only."} if x["key"] == "duties" else x for x in t["terms"] if x["key"] != "transfer"] + [{"key": "own1", "title": "Vehicle", "text": "Keep it clean."}]
    assert put(terms).status_code == 200
    got = c.get(f"{base}/letters-wording", headers=h).json()["appointment"]
    how = {x["key"]: x["how"] for x in got["terms"]}
    assert got["own"] and "transfer" not in how and (how["duties"], how["own1"], how["leave"]) == ("changed", "added", "standard")
    # saving the payroll settings keeps the wording, and the settings don't carry it
    s = c.get(f"{base}/settings", headers=h).json()
    assert "letters" not in s and c.put(f"{base}/settings", headers=h, json=s).status_code == 200
    assert c.get(f"{base}/letters-wording", headers=h).json()["appointment"]["own"]
    assert c.delete(f"{base}/letters-wording/appointment", headers=h).status_code == 200
    after = c.get(f"{base}/letters-wording", headers=h).json()
    assert not after["appointment"]["own"] and after["head"]["city"] == "Bengaluru"


def test_letters_already_on_paper_and_the_log(c, w):  # noqa: F811
    h, base = w["h"], w["base"]
    lack = c.get(f"{base}/letters", headers=h).json()["lacking"]
    assert [x["code"] for x in lack] == ["L5"]
    assert c.post(f"{base}/letters/on-paper", headers=h, json={"employee_ids": [lack[0]["id"]]}).status_code == 200
    r = c.get(f"{base}/letters", headers=h).json()
    paper = r["letters"][0]
    assert r["lacking"] == [] and paper["status"] == "paper" and paper["ref"] == ""
    assert c.post(f"/api/payroll/letters/{paper['id']}/signed", headers=h, files={"file": ("old.pdf", b"%PDF-1.4 old")}).status_code == 200
    assert c.get(f"/api/payroll/letters/{paper['id']}", headers=h).status_code == 200
    assert c.delete(f"/api/payroll/letters/{paper['id']}", headers=h).status_code == 200
    with session_factory()() as db:
        set_tenant(db, None, True)
        log = db.execute(text("select string_agg(coalesce(after::text, ''), ' ') from audit_events where client_id = :c and action like 'payroll.letter%'"), {"c": w["cid"]}).scalar()
    assert log and "15000" not in log and "Ramesh" not in log and "Anil" not in log
    level(c, w, "none")
    assert c.get(f"/api/payroll/letters/{r['letters'][1]['id']}/file.pdf", headers=h).status_code == 403


def test_rupee_sign_shows_in_the_pdf():
    """The text font has none, and used to leave a gap before every amount."""
    from pypdf import PdfReader

    from app.drafting import doc

    got = PdfReader(io.BytesIO(doc.pdf([doc.Block("p", "Pay of ₹21,000 a month")], "x"))).pages[0].extract_text()
    assert "₹" in got and "21,000 a month" in got


def _word(*lines, head=""):
    d = Document()
    for x in lines:
        p = d.add_paragraph()
        for i, part in enumerate(x if isinstance(x, list) else [x]):
            p.add_run(part).bold = i == 0
    d.sections[0].header.paragraphs[0].text = head
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _all(data):
    d = Document(io.BytesIO(data))
    return "\n".join([*(p.text for p in d.sections[0].header.paragraphs), *(p.text for p in d.paragraphs), *(x.text for t in d.tables for r in t.rows for x in r.cells)])


def test_own_template_from_upload_to_given(c, w):  # noqa: F811
    h = w["h"]
    level(c, w, "prepare")
    base = f"{w['base']}/letters-template/offer"
    send = lambda data, name="Our offer.docx": c.post(base, headers=h, files={"file": (name, data)})  # noqa: E731
    assert send(_word("Dear Name,")).status_code == 400 and send(b"PK\x03\x04 broken").status_code == 400 and send(b"%PDF-1.4", "a.pdf").status_code == 400
    # a mark cut into pieces by Word, other kinds of brackets, a heading, and a word only they know
    data = _word(["Dear {Candi", "date Na", "me}, "], "To [Address]", "You join as <<Designation>> on «Date of Joining» at Rs. {Monthly Salary}", "{Salary breakup}", "Your buddy is [Buddy]. [Strike this out]", "CTC {CTC}", head="{Company name}")
    r = send(data).json()
    got = {m["text"]: m["meaning"] for m in r["file"]["marks"]}
    assert got == {"Candidate Name": "name", "Address": "address", "Designation": "designation", "Date of Joining": "joined", "Monthly Salary": "pay_month", "Salary breakup": "pay_table", "Buddy": "ask", "Strike this out": "ask",
                   "CTC": "ask", "Company name": "company"} and not r["file"]["on"]
    lid = c.post(f"{w['base']}/letters", headers=h, json={"kind": "offer"}).json()["id"]
    url = f"/api/payroll/letters/{lid}"
    assert not c.get(url, headers=h).json()["own"]  # not before someone has checked the words
    assert c.put(base, headers=h, json={"on": True, "meaning": {"buddy": "storage_key"}}).status_code == 400
    assert c.put(base, headers=h, json={"on": True, "meaning": {"strikethisout": "keep", "ctc": "pay_year"}}).status_code == 200
    one = c.get(url, headers=h).json()
    assert one["own"] and {f["key"] for f in one["fields"]} == {"name", "address", "date", "designation", "joined", "parts", "ask:buddy"} and "Buddy" in one["missing"] and "Reports to" not in one["missing"]
    typed = {"name": "Uma & <Co>", "address": "1, A Road\nMysuru", "designation": "Clerk", "joined": "2027-02-01", "date": "2027-01-01", "ask:buddy": "Ravi"}
    assert c.put(url, headers=h, json={"text": typed, "parts": BASIC}).status_code == 200
    one = c.get(url, headers=h).json()
    assert one["missing"] == [] and one["data"]["ask:buddy"] == "Ravi" and "Uma &amp; &lt;Co&gt;" in one["html"]
    text_ = _all(c.get(f"{url}/file.docx", headers=h).content)
    for x in ("Letter Co", "Dear Uma & <Co>, ", "1, A Road\nMysuru", "You join as Clerk on 01-Feb-2027 at Rs. 25,000", "Your buddy is Ravi. [Strike this out]", "CTC 3,00,000", "House rent allowance", "1,20,000"):
        assert x in text_, x
    assert "{" not in text_ and c.get(f"{url}/file.pdf", headers=h).status_code == 409
    # once given, a new template doesn't touch it, and the file is kept as it was
    assert c.post(f"{url}/given", headers=h).status_code == 200
    assert send(_word("Another {Name}")).status_code == 200 and c.delete(base, headers=h).status_code == 200
    assert _all(c.get(f"{url}/file.docx", headers=h).content) == text_ and c.get(url, headers=h).json()["own"]
    assert c.get(f"{w['base']}/letters-wording", headers=h).json()["templates"]["offer"]["file"] is None
    assert c.post(f"{url}/reopen", headers=h).status_code == 200 and not c.get(url, headers=h).json()["own"]


@pytest.mark.parametrize("kind", ["offer", "appointment", "promotion"])
def test_the_starter_file_is_understood_and_can_be_copied(c, w, kind):  # noqa: F811
    h, admin = w["h"], w["admin"]
    base = f"{w['base']}/letters-template/{kind}"
    data = c.get(f"{base}/starter", headers=h).content
    r = c.post(base, headers=h, files={"file": ("starter.docx", data)}).json()["file"]
    assert all(m["meaning"] == m["id"].replace("signatorypost", "signatory_post") or m["meaning"].replace("_", "") == m["id"] for m in r["marks"]) and r["not_found"] == []
    other = c.post("/api/admin/clients", headers=admin, json={"name": f"Copy {kind}"}).json()["id"]
    there = f"/api/payroll/clients/{other}/letters-template/{kind}"
    assert c.post(f"{there}/copy", headers=h, json={"client_id": w["cid"]}).status_code in (403, 404)
    assert c.post(f"{there}/copy", headers=admin, json={"client_id": w["cid"]}).json()["file"]["marks"] == r["marks"]
    assert [x["id"] for x in c.get(f"{w['base']}/letters-wording", headers=admin).json()["templates"][kind]["others"] if x["name"].startswith("Copy")] == [other]
    assert c.get(f"{w['base']}/letters-wording", headers=h).json()["templates"][kind]["others"] == []  # Lena has no Payroll there
    assert c.delete(base, headers=h).status_code == 200
    assert c.get(f"{there}/file", headers=admin).content == data
    assert "storage_key" not in c.get(f"/api/payroll/clients/{other}/letters-wording", headers=admin).text


def test_own_payslip_format(c, w):  # noqa: F811
    import zipfile

    h, admin, base = w["h"], w["admin"], w["base"]
    level(c, w, "full")
    for code, name, da in (("P1", "Asha <R>", 0), ("P2", "Ravi/K", 3000)):
        parts = [{"kind": "basic", "name": "Basic", "amount": 30000}, {"kind": "hra", "name": "HRA", "amount": 10000}, *([{"kind": "da", "name": "DA", "amount": da}] if da else [])]
        assert c.post(f"{base}/employees", headers=h, json={"code": code, "name": name, "state": "Karnataka", "joined": "2026-04-01", "uan": "100000000009", "account": "123456789", "salary": {"starts": "2026-04-01", "parts": parts}}).status_code == 200
    nov = c.get(f"{base}/months/2026-11", headers=h).json()
    ids = {r["person"]["code"]: r["employee_id"] for r in nov["rows"]}
    assert c.put(f"{base}/months/2026-11", headers=h, json={"rows": [{"employee_id": ids["P2"], "loan": 500}]}).status_code == 200
    net = c.get(f"{base}/months/2026-11", headers=h).json()["totals"]["net"]
    mid = c.post(f"{base}/months/2026-11/approve", headers=h, json={"net": net}).json()["id"]
    get = lambda key: c.get(f"/api/payroll/months/{mid}/file/{key}", headers=h)  # noqa: E731
    url = f"{base}/letters-template/payslip"
    send = lambda data: c.post(url, headers=h, files={"file": ("Slip.docx", data)}).json()["file"]  # noqa: E731

    f = send(_word("{Employee Name} {Month}", "Basic {Basic} HRA [HRA] PF {PF} PT {P.Tax} Gross {Gross} Cuts {Total Deductions} Net {Net Salary} {In words}", "Leave {Leave balance}", head="{Company name}"))
    got = {m["text"]: m["meaning"] for m in f["marks"]}
    assert got == {"Employee Name": "name", "Month": "month", "Basic": "e_basic", "HRA": "e_hra", "PF": "d_pf", "P.Tax": "d_pt", "Gross": "gross", "Total Deductions": "deductions", "Net Salary": "net", "In words": "net_words", "Leave balance": "ask", "Company name": "company"}
    assert "Days paid" in f["not_found"] and "Net pay" not in f["not_found"]
    assert get("payslips").content[:4] == b"%PDF" and not c.get(f"{base}/settings", headers=h).json()["own_payslip"]
    assert "Leave balance" in c.put(url, headers=h, json={"on": True}).json()["detail"]
    assert "Sample Employee" in _all(c.post(f"{url}/sample", headers=h, json={"on": False, "meaning": {"leavebalance": "blank"}}).content)
    assert c.put(url, headers=h, json={"on": True, "meaning": {"leavebalance": "blank"}}).status_code == 200
    assert c.get(f"{base}/settings", headers=h).json()["own_payslip"]
    # Asha's lines add up; Ravi has two amounts this format has no place for
    one = _all(get(f"payslip-{ids['P1']}").content)
    for x in ("Letter Co", "Asha <R> November 2026", "Basic 30,000 HRA 10,000 PF 3,000 PT 200 Gross 40,000 Cuts 3,200 Net 36,800 Rupees thirty-six thousand eight hundred only".replace("-", " ")):
        assert x in one, (x, one)
    assert one.rstrip().endswith("Leave")
    r = get("payslips")
    assert r.status_code == 409 and "DA (Ravi/K); Loan recovery (Ravi/K)" in r.json()["detail"]

    f = send(_word("{Name}", "Basic {Basic} Others {Other earnings} Loan {Loan} Rest {Other deductions}", "{Pay table}", head="{Company name}"))
    assert c.put(url, headers=h, json={"on": True}).status_code == 200
    z = zipfile.ZipFile(io.BytesIO(get("payslips").content))
    assert z.namelist()[0] == "All payslips Nov 2026.docx" and z.namelist()[-2:] == ["Payslip P1 Asha  R  Nov 2026.docx", "Payslip P2 Ravi K Nov 2026.docx"]
    ravi, whole = _all(z.read(z.namelist()[-1])), _all(z.read(z.namelist()[0]))
    assert "Basic 30,000 Others 13,000 Loan 500 Rest 3,200" in ravi and "Loan recovery\n500" in ravi
    assert "Asha <R>" in whole and "Ravi/K" in whole and "{" not in whole and Document(io.BytesIO(z.read(z.namelist()[0]))).paragraphs[0].text == "Kiran"
    # a person's name in the heading: the heading is one for the whole file, so only the separate files are made
    send(_word("{Pay table}", head="{Name}"))
    assert c.put(url, headers=h, json={"on": True}).status_code == 200
    assert len(zipfile.ZipFile(io.BytesIO(get("payslips").content)).namelist()) == len(z.namelist()) - 1
    # the app's own sample is understood in full, and removing the format brings the standard payslip back
    f = send(c.get(f"{url}/starter", headers=h).content)
    assert f["not_found"] == [] and not [m for m in f["marks"] if m["meaning"] == "ask"]
    assert c.put(url, headers=h, json={"on": True}).status_code == 200 and get("payslips").status_code == 200
    assert c.delete(url, headers=h).status_code == 200 and get("payslips").content[:4] == b"%PDF"
    assert admin
