"""The questions of a GST registration: what may be answered, what is still open, and the answers in the portal's order."""

from __future__ import annotations

import re
from datetime import date

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

TYPES = {"regular": "Regular", "composition": "Composition", "small": "Small taxpayer, 3-day approval", "casual": "Casual"}
ENTITIES = {"proprietor": "Proprietor", "partnership": "Partnership", "llp": "LLP", "company": "Company", "opc": "One person company", "huf": "HUF", "trust": "Trust, society or AOP", "government": "Government body"}
WORD = {"proprietor": "proprietor", "partnership": "firm", "llp": "LLP", "company": "company", "opc": "company", "huf": "HUF", "trust": "trust or society", "government": "department"}
MEMBER = {"proprietor": "Proprietor", "partnership": "Partner", "llp": "Designated partner", "company": "Director", "opc": "Director", "huf": "Karta", "trust": "Trustee or committee member", "government": "Drawing and disbursing officer"}
PREMISES = {"owned": "Owned", "rented": "Rented", "consent": "Used with the owner's consent", "cowork": "Co-working", "inherited": "In the name of a late parent or ancestor", "sez": "In an SEZ"}
AGREEMENTS = {"registered": "Yes, registered", "unregistered": "Yes, not registered", "none": "No written agreement"}
PLACES = {"owned": "Owned", "rented_registered": "Rented, registered agreement", "rented_unregistered": "Rented, agreement not registered",
          "rented_none": "Rented, no agreement", "consent": "Used with the owner's consent", "cowork": "Co-working",
          "inherited": "In the name of a late parent or ancestor", "sez": "In an SEZ"}
STATES = ["Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh",
          "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala",
          "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan",
          "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal"]
REASONS = ["Crossing the threshold", "Inter-State supply", "Voluntary basis", "Selling through an e-commerce operator", "Liable to pay under reverse charge",
           "Change in constitution of the business", "Death of the proprietor", "Merger or amalgamation", "Casual taxable person", "Others"]
ACTIVITIES = ["Factory / Manufacturing", "Wholesale Business", "Retail Business", "Warehouse / Depot", "Bonded Warehouse", "Supplier of Services", "Office / Sale Office",
              "Leasing Business", "Recipient of Goods or Services", "EOU / STP / EHTP", "Works Contract", "Export", "Import", "Others"]
COMPOSITION = ["Manufacturer", "Restaurant or food, without alcohol", "Trader or other supplier"]

PAN = re.compile(r"[A-Z]{5}\d{4}[A-Z]")
T = Field("", max_length=300)


class In(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PersonIn(In):
    id: str = Field(pattern=r"^p\d{1,3}$")
    name: str = T
    father: str = T
    dob: date | None = None
    gender: str = Field("", max_length=10)
    role: str = Field("", max_length=60)
    member: bool = True  # an owner or manager of the business, not only the one who signs
    signs: bool = False
    pan: str = Field("", max_length=20)
    din: str = Field("", max_length=20)
    mobile: str = Field("", max_length=20)
    email: str = Field("", max_length=254)
    address: str = Field("", max_length=600)


class GoodsIn(In):
    code: str = Field("", max_length=10)
    name: str = T


class AddressIn(In):
    unit: str = T
    floor: str = T
    building: str = T
    road: str = T
    locality: str = T
    city: str = T
    district: str = T
    pin: str = Field("", max_length=10)


class DetailsIn(In):
    reg_type: str = Field("", max_length=20)
    entity: str = Field("", max_length=20)
    premises: str = Field("", max_length=20)
    agreement: str = Field("", max_length=20)
    legal_name: str = T
    trade_name: str = T
    pan: str = Field("", max_length=20)
    cin: str = Field("", max_length=30)
    email: str = Field("", max_length=254)
    mobile: str = Field("", max_length=20)
    state: str = Field("", max_length=60)
    address: AddressIn = Field(default_factory=AddressIn)
    start_on: date | None = None
    reason: str = Field("", max_length=80)
    activity: list[str] = Field(default_factory=list, max_length=20)
    goods: list[GoodsIn] = Field(default_factory=list, max_length=20)
    composition: str = Field("", max_length=60)
    casual_from: date | None = None
    casual_to: date | None = None
    small_ok: bool = False  # tax on sales to registered buyers stays within the limit of rule 14A
    owner_name: str = T
    owner_father: str = T
    owner_address: str = Field("", max_length=600)
    owner_relation: str = T
    portion: str = T
    area: str = Field("", max_length=30)
    since: str = Field("", max_length=30)
    people: list[PersonIn] = Field(default_factory=list, max_length=30)


def _one(v: str) -> str:
    return " ".join("".join(ch if ch.isprintable() else " " for ch in v).split())


def _tidy(v):
    if isinstance(v, str):
        return _one(v)
    if isinstance(v, list):
        return [_tidy(x) for x in v]
    return {k: _tidy(x) for k, x in v.items()} if isinstance(v, dict) else v


def clean(d: DetailsIn) -> dict:
    out = _tidy(d.model_dump(mode="json"))
    for key, allowed in (("reg_type", TYPES), ("entity", ENTITIES), ("premises", PREMISES), ("agreement", AGREEMENTS)):
        if out[key] and out[key] not in allowed:
            raise HTTPException(422, f"Unknown answer for {key}")
    if out["state"] and out["state"] not in STATES:
        raise HTTPException(422, "Choose the State from the list")
    if out["premises"] != "rented":
        out["agreement"] = ""
    out["pan"], out["cin"] = out["pan"].upper().replace(" ", ""), out["cin"].upper().replace(" ", "")
    for p in out["people"]:
        p["pan"], p["din"] = p["pan"].upper().replace(" ", ""), p["din"].replace(" ", "")
    if len({p["id"] for p in out["people"]}) != len(out["people"]):
        raise HTTPException(422, "The same person is listed twice")
    for i, p in enumerate(out["people"]):
        p["signs"] = p["signs"] and not any(x["signs"] for x in out["people"][:i])
        p["role"] = p["role"] or (MEMBER.get(out["entity"], "") if p["member"] else "Authorised signatory")
    out["goods"] = [g for g in out["goods"] if g["code"] or g["name"]]
    if out["entity"] == "proprietor":  # the PAN of the business is the person's own
        me = next((p for p in out["people"] if p["member"]), None)
        if me:
            out["pan"] = out["pan"] or me["pan"]
            me["pan"] = me["pan"] or out["pan"]
            out["legal_name"] = out["legal_name"] or me["name"]
    return out


def blank() -> dict:
    return DetailsIn().model_dump(mode="json")


def place(d: dict) -> str:
    return f"rented_{d.get('agreement') or 'registered'}" if d.get("premises") == "rented" else d.get("premises") or ""


def signatory(d: dict) -> dict | None:
    return next((p for p in d.get("people", []) if p["signs"]), None)


def members(d: dict) -> list[dict]:
    return [p for p in d.get("people", []) if p["member"]]


def other_signs(d: dict) -> bool:
    s = signatory(d)
    return bool(s and not s["member"])


def address(d: dict, state: bool = True) -> str:
    a = d.get("address") or {}
    parts = [a.get(k, "") for k in ("unit", "floor", "building", "road", "locality", "city")]
    if a.get("district") and a["district"].lower() != a.get("city", "").lower():
        parts.append(a["district"])
    out = ", ".join(x for x in parts if x)
    end = " ".join(x for x in (d.get("state", "") if state else "", a.get("pin", "")) if x)
    return ", ".join(x for x in (out, end) if x)


def business(d: dict) -> str:
    return d.get("trade_name") or d.get("legal_name") or ""


def core_gaps(d: dict) -> list[str]:
    """Without these there is no telling which documents are needed."""
    out = [label for key, label in (("reg_type", "Type of registration"), ("entity", "Type of entity"), ("premises", "Place of business"), ("legal_name", "Name as on the PAN card")) if not d.get(key)]
    if d.get("premises") == "rented" and not d.get("agreement"):
        out.append("Is there a rent agreement")
    if not members(d) or any(not p["name"] for p in d["people"]):
        out.append(f"Name of the {MEMBER.get(d.get('entity'), 'owner').lower()}")
    elif not signatory(d):
        out.append("Who will sign the application")
    return out


def gaps(d: dict) -> list[str]:
    """What the portal will ask and nobody has answered yet, or what can't be right."""
    out = core_gaps(d)
    a = d.get("address") or {}

    def want(ok, label: str) -> None:
        if not ok:
            out.append(label)

    want(d["trade_name"], "Trade name")
    want(PAN.fullmatch(d["pan"]), "PAN of the business" if not d["pan"] else "PAN of the business is not in the right form")
    want(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", d["email"]), "Email for the portal")
    want(re.fullmatch(r"(?:\+?91)?[6-9]\d{9}", re.sub(r"[\s-]", "", d["mobile"])), "Mobile for the portal")
    want(d["state"], "State")
    want(a["road"] or a["locality"], "Road or locality")
    want(a["unit"] or a["building"], "Building or door number")
    want(a["city"], "City, town or village")
    want(a["district"], "District")
    want(re.fullmatch(r"[1-9]\d{5}", a["pin"]), "PIN code")
    want(d["start_on"], "Date the business started")
    want(d["reason"], "Reason to register")
    want(d["activity"], "Nature of business")
    want(d["goods"], "Goods or services")
    if d["entity"] in ("company", "opc", "llp"):
        want(d["cin"], "LLP identification number" if d["entity"] == "llp" else "Company number (CIN)")
    if d["reg_type"] == "composition":
        want(d["composition"], "Category for composition")
    if d["reg_type"] == "casual":
        want(d["casual_from"] and d["casual_to"], "Period of the casual business")
    if d["reg_type"] == "small":
        want(d["small_ok"], "Confirmation for the 3-day approval")
    if place(d) in ("consent", "rented_none", "rented_unregistered", "rented_registered", "cowork"):
        want(d["owner_name"], "Name of the owner of the premises")
    if place(d) == "inherited":
        want(d["owner_name"], "Name of the late owner of the premises")
    if place(d) == "consent":
        want(d["owner_father"], "Owner's father's or mother's name")
        want(d["owner_address"], "Owner's address")
        want(d["owner_relation"], "How the owner is related")
        want(d["portion"], "Which part of the premises is used")
        want(d["area"], "Area in square feet")
    if place(d) == "rented_none":
        want(d["since"], "Since when the premises are used")
    for p in d["people"]:
        n = p["name"] or "one person"
        for key, label in (("father", "Father's name"), ("dob", "Date of birth"), ("gender", "Gender"), ("mobile", "Mobile"), ("email", "Email"), ("address", "Home address")):
            want(p[key], f"{label} of {n}")
        want(PAN.fullmatch(p["pan"]), f"PAN of {n}")
        if d["entity"] in ("company", "opc", "llp") and p["member"]:
            want(re.fullmatch(r"\d{8}", p["din"]), f"DIN of {n}")
    return list(dict.fromkeys(out))


def dmy(v: str | date | None) -> str:
    if isinstance(v, date):
        return v.strftime("%d-%m-%Y")
    return "-".join(reversed(v.split("-"))) if v else ""


def sheet(d: dict) -> list[dict]:
    """Every answer in the order the portal asks. A copy button stands next to each."""
    a = d["address"]
    kind = place(d)
    given = {"owned": "Own", "consent": "Consent", "cowork": "Shared", "inherited": "Own", "sez": "Others", "": ""}.get(kind, "Rented")
    out: list[dict] = []

    def part(title: str, *rows: tuple[str, str | None], note: str | None = None) -> None:
        out.append({"title": title, "note": note, "rows": [{"label": k, "value": v or ""} for k, v in rows if v is not None]})

    part("Part A: start", ("I am a", "Taxpayer"), ("State", d["state"]), ("District", a["district"]), ("Legal name, as on the PAN", d["legal_name"]), ("PAN", d["pan"]),
         ("Email", d["email"]), ("Mobile", d["mobile"]), note="The portal then sends one OTP to this mobile and one to this email, and gives the TRN.")
    part("Business details", ("Trade name", d["trade_name"]), ("Constitution of business", ENTITIES.get(d["entity"], "")),
         ("Casual taxable person", "Yes" if d["reg_type"] == "casual" else "No"),
         ("Casual: from", dmy(d["casual_from"]) if d["reg_type"] == "casual" else None), ("Casual: to", dmy(d["casual_to"]) if d["reg_type"] == "casual" else None),
         ("Option for composition", "Yes" if d["reg_type"] == "composition" else "No"), ("Composition category", d["composition"] if d["reg_type"] == "composition" else None),
         ("Option for registration under rule 14A", "Yes" if d["reg_type"] == "small" else "No"), ("Reason to obtain registration", d["reason"]),
         ("Date the business commenced", dmy(d["start_on"])), ("CIN or LLPIN", d["cin"] if d["entity"] in ("company", "opc", "llp") else None))
    for p in d["people"]:
        part(f"{p['role'] or 'Person'}: {p['name']}" + (", signs the application" if p["signs"] and p["member"] else ""), ("Name", p["name"]), ("Father's name", p["father"]), ("Date of birth", dmy(p["dob"])),
             ("Gender", p["gender"]), ("Mobile", p["mobile"]), ("Email", p["email"]), ("Designation", p["role"]), ("DIN", p["din"] if d["entity"] in ("company", "opc", "llp") else None),
             ("PAN", p["pan"]), ("Home address", p["address"]))
    part("Principal place of business", ("Building or flat no.", a["unit"]), ("Floor", a["floor"]), ("Name of the building", a["building"]), ("Road or street", a["road"]),
         ("Locality", a["locality"]), ("City, town or village", a["city"]), ("District", a["district"]), ("State", d["state"]), ("PIN code", a["pin"]),
         ("Email", d["email"]), ("Mobile", d["mobile"]), ("Nature of possession", given), ("Nature of business activity", ", ".join(d["activity"])))
    part("Goods and services", *[(f"HSN or SAC {g['code']}" if g["code"] else "Goods or service", g["name"]) for g in d["goods"]])
    return out
