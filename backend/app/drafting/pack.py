"""What staff take to the AI: instructions, the facts and the text of the ticked files, all with codes for private details."""

from __future__ import annotations

import hashlib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.drafting.mask import KINDS, Known, Masker
from app.models import Client, ClientContact, Draft, DraftFile, Firm, PortalAccess, PortalUser, RegItem, Registration, TrackerNotice

ONE_PASTE = 60_000  # characters an AI's box takes without trouble; more goes as a file
AREA = {"gst": "GST", "income_tax": "income tax", "roc": "Registrar of Companies (ROC)", "other": "government"}
FORMS = ((r"ASMT-?\s?10", "Form ASMT-11"), (r"REG-?\s?17", "Form REG-18"), (r"DRC-?\s?01A", "Part B of Form DRC-01A"),
         (r"show cause notice u/s 7[34]A?", "Form DRC-06"))


def dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def instructions(n: TrackerNotice | None) -> str:
    form = next((f for rx, f in FORMS if n and n.area == "gst" and re.search(rx, n.name, re.I)), None)
    return f"""You are helping a chartered accountant in India reply to a {AREA[n.area if n else "other"]} notice. Use only the notice, the facts and the papers given below or attached.

Private details are replaced by codes in square brackets, such as [CLIENT] or [GSTIN-1]. Write each code exactly as it is given. Never change a code, make up a new one or guess what it stands for.

Give your answer under these four headings, in this order:

## Points raised
Every point the officer has raised, one line each, with the amount and the period.

## Documents needed
The documents still needed from the client, one line each. Write None if nothing is needed.

## Reply
The complete reply{f" for {form}" if form else ""}, in formal English, ready to be signed. Start with the addressee and the subject, refer to the notice by its number and date, answer point by point, use tables for figures, and end with the prayer.

## Sections and judgments
Every section, rule, notification, circular and judgment used in the reply, one line each. If you are not sure that a judgment exists, leave it out of the reply as well.

Do not invent facts or figures. Write "to be confirmed" where something is missing."""


PAPER = {"resolution": ("resolution", "The complete resolution as a certified copy, for the letterhead of the entity: a board resolution for a company, a resolution of the managing committee or trustees for a society or trust. It authorises the person named to apply for registration under GST, to sign and submit papers, to receive and give one-time passwords and to appear before the officers. After it, on its own under a heading, write the acceptance by that person."),
         "authority": ("authorisation letter", "The complete letter, by which all the people who sign it authorise the person named to apply for registration under GST, to sign and submit papers, to receive and give one-time passwords and to appear before the officers. End with the acceptance by that person, if that person is not the only one signing.")}


def paper_instructions(kind: str) -> str:
    what, ask = PAPER[kind]
    return f"""You are helping a chartered accountant in India write {'an' if what[0] in 'aeiou' else 'a'} {what} for a GST registration. Use only the facts given below.

Private details are replaced by codes in square brackets, such as [CLIENT] or [PERSON-1]. Write each code exactly as it is given. Never change a code, make up a new one or guess what it stands for.

Give your answer under these two headings, in this order:

## Document
{ask} Use formal English, one page if possible. Leave a line of underscores for the date, the place, the time of a meeting and each signature, with the name and position of the person below it.

## Sections and judgments
Every section and rule named in the document, one line each. Write None if there is none.

Do not invent facts."""


def ready_made(db: Session, d: Draft) -> str:
    return paper_instructions(d.kind) if d.kind in PAPER else instructions(notice_of(db, d))


def _registration(db: Session, d: Draft) -> dict | None:
    """The answers of the GST registration this paper is written for."""
    if d.kind not in PAPER:
        return None
    r = db.scalar(select(Registration).join(RegItem, RegItem.registration_id == Registration.id).where(RegItem.draft_id == d.id).limit(1))
    return r.details if r else None


def notice_of(db: Session, d: Draft) -> TrackerNotice | None:
    if d.tracker_notice is None:
        return None
    return db.scalar(select(TrackerNotice).where(TrackerNotice.firm_id == d.firm_id, TrackerNotice.tracker_id == d.tracker_notice, TrackerNotice.client_id == d.client_id))


def picked(db: Session, d: Draft) -> list[DraftFile]:
    rows = list(db.scalars(select(DraftFile).where(DraftFile.draft_id == d.id, DraftFile.picked).order_by(DraftFile.id)))
    return sorted(rows, key=lambda f: not f.source.startswith("tracker:"))


def known(db: Session, d: Draft, n: TrackerNotice | None, files: list[DraftFile]) -> Known:
    c = db.get(Client, d.client_id)
    firm = db.get(Firm, d.firm_id)
    t, prof = (n.known if n else None) or {}, c.fs_profile or {}
    people = [x.name for x in db.scalars(select(ClientContact).where(ClientContact.client_id == c.id))]
    ids = [("GSTIN", c.gstin), ("PAN", c.pan), ("PAN", t.get("pan")), ("TAN", t.get("tan")), ("CIN", t.get("cin"))]
    ids += [("GSTIN", g) for g in t.get("gstins", [])] + ([("NOTICE-NO", n.number)] if n else [])
    for o in c.orgs:
        ids += [("GSTIN", x.get("gstin")) for x in o.locations or []]
    for g in [v for k, v in ids if k == "GSTIN" and v and len(v) == 15]:
        ids.append(("PAN", g[2:12]))
    ids.append(("PHONE", t.get("mobile")))
    for u in db.scalars(select(PortalUser).join(PortalAccess, PortalAccess.portal_user_id == PortalUser.id).where(PortalAccess.client_id == c.id)):
        people.append(u.name)
    for s in prof.get("signatories") or []:
        if isinstance(s, dict):
            people.append(str(s.get("name") or ""))
            ids += [("CIN", s.get(k)) for k in ("din", "membership_no") if s.get(k)]
    ids += [("CIN", prof.get(k)) for k in ("id_no", "cin", "llpin") if isinstance(prof.get(k), str)]
    names = [c.name, t.get("name") or "", *(o.name for o in c.orgs)]
    places = [t.get("address"), prof.get("address")]
    reg = _registration(db, d)
    if reg:
        from app.registration.form import address

        names = [reg["legal_name"], reg["trade_name"], *names]
        people += [x for p in reg["people"] for x in (p["name"], p["father"])] + [reg["owner_name"], reg["owner_father"]]
        ids += [("PAN", reg["pan"]), ("CIN", reg["cin"]), ("PHONE", reg["mobile"])] + [(k, p[f]) for p in reg["people"] for k, f in (("PAN", "pan"), ("CIN", "din"), ("PHONE", "mobile"))]
        places += [address(reg), address(reg, state=False), reg["owner_address"], *(p["address"] for p in reg["people"])]
    person = (t.get("person") or "").strip()
    return Known(client=[x for x in dict.fromkeys(names) if x], people=[p for p in dict.fromkeys([*people, person]) if len(p) > 3],
                 parties=[x for x in [firm.name, firm.sister_name or "", *(p for f in files for p in f.names or [])] if x],
                 addresses=[a for a in places if isinstance(a, str) and a.strip()],
                 ids=list(dict.fromkeys((k, str(v).strip()) for k, v in ids if v and str(v).strip())))


def build(db: Session, d: Draft) -> dict:
    """The clean copy, made anew each time from what is ticked now. Codes already given stay the same."""
    n, files = notice_of(db, d), picked(db, d)
    what = known(db, d, n, files)
    first = Masker(what, d.codes, d.hide or [], d.show or [])
    _texts(db, d, n, files, first)
    m = Masker(what, first.codes, d.hide or [], d.show or [])  # again, now that names found in one paper are known for the others
    head, parts = _texts(db, d, n, files, m)
    d.codes = m.codes
    papers = "\n\n".join(f"===== {p['title']} =====\n{p['text']}" for p in parts)
    return {"instructions": head, "papers": papers, "parts": parts, "one": len(head) + len(papers) <= ONE_PASTE,
            "waiting": sum(f.state == "reading" for f in files), "failed": [f.filename for f in files if f.state == "failed"],
            "hash": hashlib.sha256((head + "\n" + papers).encode()).hexdigest(),
            "codes": [{"code": c, "kind": KINDS[v["kind"]], "value": v["value"], "times": m.used[c]} for c, v in m.codes.items() if c in m.used],
            "hidden": d.hide or [], "shown": d.show or []}


def _texts(db: Session, d: Draft, n: TrackerNotice | None, files: list[DraftFile], m: Masker) -> tuple[str, list[dict]]:
    head = m.text(d.instructions if d.instructions is not None else ready_made(db, d))
    facts = []
    if n:
        facts = [f"Notice: {n.name}, {n.act}", f"Notice No: {n.number}", f"Date of notice: {dmy(n.dated)}", f"Reply due: {dmy(n.due_on)}", f"Issued by: {n.authority}"]
        facts += [f"Period: {n.period}"] * bool(n.period) + [f"Amount: {n.amount}"] * bool(n.amount)
        facts.append(f"Client: {db.get(Client, d.client_id).name}")
    if d.facts.strip():
        facts += ["", "What the client and we say:"] * bool(n) + [d.facts.strip()]
    parts = [{"title": "Facts", "id": None, "text": m.text("\n".join(facts)), "scanned": False, "warning": None}] if facts else []
    for i, f in enumerate((f for f in files if f.state == "ready"), 1):
        parts.append({"title": m.text(f"Paper {i}: {f.label}"), "id": f.id, "text": m.text(f.text), "scanned": f.scanned, "warning": f.warning})
    return head, parts
