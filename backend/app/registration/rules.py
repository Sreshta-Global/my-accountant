"""Which papers a GST registration needs. The list a firm starts with is here; its admin changes it on the Document rules page.

Never changed by itself: a new circular is read by a person, who edits the list or takes a new version of the app."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, field_validator

from app.registration import form

BASIS = "CBIC Circular 257/03/2026-GST and Notification 05/2026-Central Tax, both of 26-Oct-2026"
CHECKED_ON = date(2026, 12, 28)
CHECK_EVERY = 31  # days
LOOKS = {"entity_name": "Name of the business", "person_name": "Name of the person", "owner_name": "Name of the owner of the premises", "people": "Names of all partners or directors",
         "pan": "PAN of the business", "person_pan": "PAN of the person", "cin": "Company or LLP number", "address": "Address and PIN code", "ifsc": "IFSC and account", "date": "Date of the paper"}
PAPERS = {"noc": "Consent letter (NOC)", "undertaking": "Undertaking for premises without an agreement", "resolution": "Resolution", "authority": "Authorisation letter"}
ALL = list(form.ENTITIES)
CORPORATE = ["llp", "company", "opc"]
FRESH = "Recent colour photo, full face, one person. Not cut from an ID card."
OWNERSHIP = "Any one: latest property tax receipt, municipal khata, or latest electricity or water bill"


class RuleIn(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9_]{2,40}$")
    name: str = Field(min_length=2, max_length=150)  # {word}: firm, company...; {person}: for one of each person
    help: str = Field("", max_length=400)
    entities: list[str] = Field(default_factory=list, max_length=10)  # empty: all
    places: list[str] = Field(default_factory=list, max_length=10)
    types: list[str] = Field(default_factory=list, max_length=10)
    each: str = Field("once", pattern="^(once|member|signatory|person)$")
    only_other: bool = False  # only when someone other than an owner signs
    must: bool = True
    private: bool = False
    photo: bool = False
    upload: bool = True
    paper: str | None = Field(None, pattern="^(noc|undertaking|resolution|authority)$")
    look: list[str] = Field(default_factory=list, max_length=10)
    start: date | None = None  # asked from this day
    end: date | None = None  # and not after this one

    @field_validator("entities")
    @classmethod
    def _e(cls, v):
        return _known(v, form.ENTITIES)

    @field_validator("places")
    @classmethod
    def _p(cls, v):
        return _known(v, form.PLACES)

    @field_validator("types")
    @classmethod
    def _t(cls, v):
        return _known(v, form.TYPES)

    @field_validator("look")
    @classmethod
    def _l(cls, v):
        return _known(v, LOOKS)


def _known(v: list[str], allowed) -> list[str]:
    if any(x not in allowed for x in v):
        raise ValueError("unknown choice")
    return v


DEFAULTS: list[dict] = [RuleIn(**x).model_dump(mode="json") for x in (
    dict(key="pan", name="PAN card of the {word}", entities=[e for e in ALL if e != "proprietor"], upload=False, look=["entity_name", "pan"],
         help="A clear copy. The name is typed in the form exactly as printed."),
    dict(key="deed", name="Partnership deed", entities=["partnership"], look=["entity_name", "people"], help="All pages, with the latest changes."),
    dict(key="coi", name="Certificate of incorporation", entities=CORPORATE, look=["entity_name", "cin"]),
    dict(key="trust", name="Registration certificate or deed", entities=["trust"], look=["entity_name"]),
    dict(key="constitution", name="Proof of how the {word} was set up", entities=["government"], look=["entity_name"], help="Such as the government order or notification."),
    dict(key="ddo", name="Appointment letter of the Drawing and Disbursing Officer", entities=["government"], look=["people"]),
    dict(key="photo", name="Photo of {person}", each="person", photo=True, help=FRESH),
    dict(key="person_pan", name="PAN card of {person}", each="person", upload=False, look=["person_name", "person_pan"], help="A clear copy of the front side."),
    dict(key="aadhaar", name="Aadhaar of {person}", each="signatory", private=True, upload=False, look=["person_name"],
         help="Both sides. The mobile linked to it gets the Aadhaar OTP."),
    dict(key="own_proof", name="Ownership paper of the premises", places=["owned"], look=["entity_name", "address", "date"], help=f"{OWNERSHIP}, in the name of the applicant."),
    dict(key="agreement", name="Rent agreement", places=["rented_registered", "rented_unregistered"], look=["entity_name", "owner_name", "address"],
         help="Signed by both sides, in force today."),
    dict(key="landlord_proof", name="Ownership paper in the landlord's name", places=["rented_unregistered"], look=["owner_name", "address", "date"],
         help=f"{OWNERSHIP}. If the electricity or water connection is in the tenant's own name, that latest bill is enough."),
    dict(key="tenant_bill", name="Electricity or water bill in the tenant's name", places=["rented_none"], look=["entity_name", "address", "date"], help="The latest bill."),
    dict(key="undertaking", name="Undertaking for the premises, signed", places=["rented_none"], paper="undertaking", look=["entity_name", "address"]),
    dict(key="owner_proof", name="Ownership paper in the owner's name", places=["consent"], look=["owner_name", "address", "date"], help=f"{OWNERSHIP}."),
    dict(key="noc", name="Owner's consent letter (NOC), signed", places=["consent"], paper="noc", look=["owner_name", "entity_name", "address"],
         help="All owners sign when there is more than one."),
    dict(key="desk", name="Co-working agreement", places=["cowork"], look=["entity_name", "address"], help="It must name the desk or cabin and the period."),
    dict(key="provider_proof", name="Co-working provider's ownership paper or registered lease", places=["cowork"], look=["owner_name", "address"]),
    dict(key="death", name="Death certificate of the late owner", places=["inherited"], look=["owner_name"]),
    dict(key="heir_affidavit", name="Affidavit of the legal heir", places=["inherited"], look=["person_name", "owner_name", "address"],
         help="On stamp paper of at least ₹100, sworn before a notary or magistrate, in the format of Annexure IV of the circular."),
    dict(key="late_proof", name="Ownership paper in the late owner's or the applicant's name", places=["inherited"], look=["address", "date"], help=f"{OWNERSHIP}."),
    dict(key="sez", name="Letter of approval of the SEZ unit or developer", places=["sez"], look=["entity_name", "address", "date"],
         help="Issued by the Development Commissioner, and valid today."),
    dict(key="authority", name="Authorisation letter, signed", entities=["partnership", "llp", "opc", "government"], paper="authority", look=["entity_name", "people"],
         help="Signed by all the partners, the director or the head of the office."),
    dict(key="authority_other", name="Authorisation letter, signed", entities=["proprietor", "huf"], only_other=True, paper="authority", look=["people"], help="Signed by the proprietor or the Karta."),
    dict(key="resolution", name="Resolution and the signatory's acceptance, signed", entities=["company", "trust"], paper="resolution", look=["entity_name", "people"],
         help="A certified copy, with the acceptance of the person who signs."),
    dict(key="bank", name="Bank proof", must=False, look=["entity_name", "ifsc"],
         help="Cancelled cheque, first page of the passbook or a statement. It can also be added after registration, within 30 days and before the first GSTR-1."),
)]


def name_of(rule: dict, d: dict, person: dict | None) -> str:
    return rule["name"].replace("{word}", form.WORD.get(d["entity"], "business")).replace("{person}", person["name"] if person else "the signatory")[:200]


def applies(rule: dict, d: dict, on: date) -> bool:
    day = on.isoformat()
    return ((not rule["entities"] or d["entity"] in rule["entities"]) and (not rule["places"] or form.place(d) in rule["places"])
            and (not rule["types"] or d["reg_type"] in rule["types"]) and (not rule["only_other"] or form.other_signs(d))
            and (not rule["start"] or rule["start"] <= day) and (not rule["end"] or day <= rule["end"]))


def wanted(items: list[dict], d: dict, on: date) -> list[dict]:
    """The checklist for these answers on this day."""
    out = []
    for r in items:
        if not applies(r, d, on):
            continue
        s = form.signatory(d)
        who = {"once": [None], "member": form.members(d), "person": d["people"], "signatory": [s] if s else []}[r["each"]]
        for p in who:
            out.append({"key": r["key"] + (f":{p['id']}" if p else ""), "person": p["id"] if p else None, "name": name_of(r, d, p), "help": r["help"] or None,
                        "must": r["must"], "private": r["private"], "photo": r["photo"], "upload": r["upload"], "paper": r["paper"], "look": r["look"]})
    return out
