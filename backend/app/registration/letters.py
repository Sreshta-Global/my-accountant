"""The letters whose wording the Department has fixed: the owner's consent (Annexure VI) and the undertaking for premises without
an agreement (Annexure V). They are filled from the answers here. Resolutions and authorisations are written under Drafting."""

from __future__ import annotations

import re
from datetime import date
from html import escape

from app.registration import form

NOC = """Date: {date}

TO WHOMSOEVER IT MAY CONCERN

I, {owner}, son/daughter of {owner_father}, residing at {owner_address}, am the owner of the premises at {premises}.

I have no objection to {applicant} using these premises as its principal place of business, for registration under the Goods and Services Tax law and for carrying on its business.

My relationship with the applicant: {relation}.

Premises allotted to the applicant: {portion}, measuring about {area} square feet. This part is independent, marked out and given only to the applicant.

I give this consent voluntarily, of my own free will.


Signature of the owner:

Name: {owner}

PAN: ____________________

Contact number: ____________________"""

UNDERTAKING = """Date: {date}

UNDERTAKING

I, {person}, son/daughter of {person_father}, aged {age} years, residing at {person_address}, state as follows for {applicant}.

I am an Indian citizen. I am the proprietor, promoter or authorised signatory of {applicant}.

{applicant} carries on its business at {premises}. The landlord of these premises is {owner}.

The premises have been in the possession and use of {applicant} since {since}. There is no written rent agreement.

The latest electricity or water bill for these premises, in the name of the tenant, is attached.

{applicant} is responsible for the charges for electricity, water and other services at these premises, and for following the Goods and Services Tax law at this place of business.

What is stated here is true to the best of my knowledge.


Signature:

Name: {person}

For {applicant}"""

FIELDS = {"date": "Date", "owner": "Owner's name", "owner_father": "Owner's father's or mother's name", "owner_address": "Owner's address", "premises": "Address of the premises",
          "applicant": "Name of the business", "relation": "How the owner is related", "portion": "Which part of the premises is used", "area": "Area in square feet",
          "person": "Name of the person who signs", "person_father": "Father's name of the person who signs", "age": "Date of birth of the person who signs",
          "person_address": "Home address of the person who signs", "since": "Since when the premises are used"}


def values(d: dict, today: date) -> dict[str, str]:
    s = form.signatory(d) or {}
    age = ""
    if s.get("dob"):
        b = date.fromisoformat(s["dob"])
        age = str(today.year - b.year - ((today.month, today.day) < (b.month, b.day)))
    trade, legal = d["trade_name"], d["legal_name"]
    name = legal or trade
    if d["entity"] == "proprietor" and trade and trade.casefold() != legal.casefold():
        name = f"M/s {trade}, proprietor {legal}"
    elif name:
        name = f"M/s {name}"
    return {"date": form.dmy(today), "owner": d["owner_name"], "owner_father": d["owner_father"], "owner_address": d["owner_address"], "premises": form.address(d),
            "applicant": name, "relation": d["owner_relation"], "portion": d["portion"], "area": d["area"], "person": s.get("name", ""), "person_father": s.get("father", ""),
            "age": age, "person_address": s.get("address", ""), "since": d["since"]}


def unknown(wording: str) -> list[str]:
    return sorted(set(re.findall(r"\{(\w+)\}", wording)) - set(FIELDS))


def fill(wording: str, d: dict, today: date) -> tuple[str, list[str]]:
    """As the HTML that Word and PDF are made from, and what is still open. A gap is left as a line to write on."""
    v = values(d, today)
    lost = [FIELDS[k] for k in dict.fromkeys(re.findall(r"\{(\w+)\}", wording)) if k in FIELDS and not v[k]]
    out = []
    for para in re.split(r"\n\s*\n", wording.replace("\r\n", "\n").strip()):
        t = " ".join(para.split())
        html = re.sub(r"\{(\w+)\}", lambda m: escape(v.get(m.group(1)) or "____________________", quote=False), escape(t, quote=False))
        html = "<br><br>" * t.startswith("Signature") + html  # room to sign
        out.append(f"<p><b>{html}</b></p>" if t.isupper() else f"<p>{html}</p>")
    return "".join(out), lost


def facts(d: dict, kind: str) -> str:
    """What the AI is told for a resolution or an authorisation. Under Drafting the private parts of it become codes."""
    s = form.signatory(d) or {}
    who = "\n".join(f"{i}. {p['name']}, {p['role'].lower()}" for i, p in enumerate(form.members(d), 1))
    out = [f"Kind of entity: {form.ENTITIES[d['entity']]}", f"Name: {d['legal_name']}", f"Type of GST registration: {form.TYPES[d['reg_type']]}", f"State: {d['state']}",
           f"Place of business: {form.address(d)}", f"Person authorised to sign and act: {s.get('name', '')}, {(s.get('role') or '').lower()}", f"People who sign this paper:\n{who}"]
    if kind == "resolution":
        out.append("Date and place of the meeting: to be filled by hand")
    return "\n".join(x for x in out if not x.endswith(": "))
