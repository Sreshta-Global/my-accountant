"""What the work tracker holds of a client, put where a GST registration asks for it.

Only empty answers are filled. An answer someone gave is never written over, and a person looks through all of it before the list is made."""

from __future__ import annotations

import copy
import re
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Client, Registration, TrackerClient
from app.registration import form

PERSON = {"father": "Father's name", "dob": "Date of birth", "gender": "Gender", "pan": "PAN", "din": "DIN", "mobile": "Mobile", "email": "Email", "address": "Home address"}
# by a word in the tracker's entity type, which each firm names itself; the first that fits
ENTITIES = (("llp", ("llp", "limited liability")), ("partnership", ("partner",)), ("opc", ("one person", "opc")), ("company", ("company", "limited", "section 8")),
            ("proprietor", ("propriet", "individual")), ("huf", ("huf", "hindu")), ("trust", ("trust", "society", "club", "aop", "association")), ("government", ("government", "local authority")))


def entity_of(name: str) -> str:
    return next((e for e, words in ENTITIES if any(w in name.lower() for w in words)), "")


class PersonIn(BaseModel):
    name: str = Field(max_length=300)
    father: str | None = Field(None, max_length=300)
    dob: date | None = None
    gender: str | None = Field(None, max_length=10)
    pan: str | None = Field(None, max_length=20)
    din: str | None = Field(None, max_length=20)
    mobile: str | None = Field(None, max_length=20)
    email: str | None = Field(None, max_length=254)
    address: str | None = Field(None, max_length=600)
    signs: bool = False


class ClientIn(BaseModel):
    id: int = Field(gt=0)
    pan: str | None = Field(None, max_length=12)
    entity: str = Field("", max_length=100)
    cin: str | None = Field(None, max_length=30)
    email: str | None = Field(None, max_length=254)
    mobile: str | None = Field(None, max_length=20)
    address: str | None = Field(None, max_length=600)
    has_gstin: bool = False
    people: list[PersonIn] = Field(default_factory=list, max_length=30)


def split_address(text: str | None) -> tuple[dict, str]:
    """One line cut into the portal's boxes as well as commas allow, and the State."""
    text = re.sub(r"\s+", " ", text or "")
    pin = re.search(r"(?<!\d)([1-9]\d{2}) ?(\d{3})(?!\d)", text)
    if pin:
        text = text[:pin.start()] + "," + text[pin.end():]
    state = max((s for s in form.STATES if re.search(rf"\b{re.escape(s)}\b", text, re.I)), key=len, default="")
    parts = [re.sub(r"(?i)\bpin(\s*code)?\b\s*[:.-]*\s*$", "", p).strip(" .-:") for p in re.split(r"[,;]", text)]
    parts = [p for p in parts if p and p.lower() not in (state.lower(), "india")]
    out = {"pin": "".join(pin.groups()) if pin else ""}
    if state in ("Delhi", "Chandigarh"):  # a city and a State in one
        out["city"] = state if state == "Chandigarh" or not parts or parts[-1].lower() != "new delhi" else parts.pop()
    elif len(parts) >= 3:
        out["city"] = parts.pop()
    if len(parts) >= 3:
        out["locality"] = parts.pop()
    if len(parts) >= 2:
        out["unit"] = parts.pop(0)
    out["road"] = ", ".join(parts)
    return out, state


def _same(p: dict, k: dict) -> bool:
    for key in ("din", "pan"):
        if p[key] and k.get(key):
            return p[key] == k[key]
    return bool(p["name"]) and re.sub(r"[^a-z]", "", p["name"].lower()) == re.sub(r"[^a-z]", "", k["name"].lower())


def fill(details: dict, known: dict | None) -> tuple[dict, list[str]]:
    """The answers with the empty ones filled, and what was filled, in words."""
    if not known:
        return details, []
    d, said = copy.deepcopy(details), []
    entity = entity_of(known["entity"])
    if entity and not d["entity"]:
        d["entity"] = entity
        said.append("Type of entity")
    company = d["entity"] in ("company", "opc", "llp")
    for key, label in (("cin", "LLPIN" if d["entity"] == "llp" else "CIN"), ("mobile", "Mobile"), ("email", "Email")):
        if known.get(key) and not d[key] and (key != "cin" or company):
            d[key] = known[key]
            said.append(label)
    # one that has a GSTIN registers another place now, so the address on record is not the one asked for
    if known.get("address") and not known["has_gstin"] and not any(d["address"].values()):
        parts, state = split_address(known["address"])
        d["address"].update(parts)
        d["state"] = d["state"] or state
        said.append("Address")
    members = [p for p in d["people"] if p["member"]]
    if known["people"] and not any(p["name"] for p in members):  # nobody named yet: all of them
        first = members[0] if members else None
        d["people"] = [p for p in d["people"] if not p["member"]]
        free = max([int(p["id"][1:]) for p in d["people"]] or [0])
        blank, signed = form.PersonIn(id="p1").model_dump(mode="json"), any(p["signs"] for p in d["people"])
        new = []
        for k in known["people"][:30 - len(d["people"])]:
            free += 1
            new.append({**blank, **{x: k.get(x) or blank[x] for x in ("name", *PERSON)}, "id": f"p{free}", "role": form.MEMBER.get(d["entity"], ""), "signs": k["signs"] and not signed})
        if first:  # what was typed of the first one without the name
            new[0].update({x: first[x] for x in PERSON if first[x]})
        if not company:
            for p in new:
                p["din"] = ""
        if len(new) == 1 and not signed:
            new[0]["signs"] = True
        d["people"] = new + d["people"]
        said += [p["name"] for p in new]
    else:
        for p in members:
            k = next((k for k in known["people"] if _same(p, k)), None)
            got = [x for x in PERSON if k and k.get(x) and not p[x] and (x != "din" or company)]
            p.update({x: k[x] for x in got})
            said += [f"{PERSON[x]} of {p['name']}" for x in got]
        if d["entity"] and not d["people"]:  # the form opens with one to fill in
            d["people"] = [{**form.PersonIn(id="p1", signs=True).model_dump(mode="json"), "role": form.MEMBER[d["entity"]]}]
    return d, said


def start(c: Client) -> dict:
    """The answers a new registration begins with."""
    d = form.blank()
    d.update(legal_name=c.name, pan=(c.pan or "").upper(), state=next((s for s in form.STATES if c.state and s.lower() == c.state.strip().lower()), ""))
    return fill(d, c.tracker_details)[0]


def store(db: Session, firm_id: int, rows: list[ClientIn]) -> None:
    """The tracker's clients, matched as they are linked or by the same PAN. What it no longer sends is taken away."""
    from app.api.auth import client_pan

    clients = list(db.scalars(select(Client).where(Client.firm_id == firm_id)))
    link = dict(db.execute(select(TrackerClient.client_id, TrackerClient.tracker_id).where(TrackerClient.firm_id == firm_id)).all())
    by_id = {r.id: r for r in rows}
    by_pan: dict[str, list[ClientIn]] = {}
    for r in rows:
        if r.pan:
            by_pan.setdefault(r.pan.strip().upper(), []).append(r)
    pans = [client_pan(c) for c in clients]
    for c, pan in zip(clients, pans):
        same = by_pan.get(pan, []) if pan and pans.count(pan) == 1 else []
        row = by_id.get(link[c.id]) if c.id in link else same[0] if len(same) == 1 else None
        now = row.model_dump(mode="json", exclude={"id", "pan"}) if row else None
        if c.tracker_details == now:
            continue
        c.tracker_details = now
        # one that nobody has answered anything in takes it at once; in the others a person sees it filled in and saves
        for r in db.scalars(select(Registration).where(Registration.client_id == c.id, Registration.rev == 0, Registration.confirmed_at.is_(None), Registration.arn.is_(None))):
            r.details = fill(r.details, now)[0]
    db.flush()
