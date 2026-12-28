"""Files attached to a registration in the work tracker, put under the right document of the checklist here.

By the document they were attached to there, their name and, when that leaves a choice, what is written in them. A file goes to
its place only when one place fits; otherwise a person chooses. Placed files are still checked by a person, like any other."""

from __future__ import annotations

import re

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt, encrypt
from app.models import Job, RegFile, RegItem, Registration, RegTrackerFile
from app.portal.view import today
from app.registration import check, service, source

# words in the document's or the file's name, and the rules they can stand for
KINDS = (
    (r"aadh?aar|adhaar|adhar", ("aadhaar",)),
    (r"photo", ("photo",)),
    (r"\bpan\b", ("pan", "person_pan")),
    (r"cheque|bank|passbook", ("bank",)),
    (r"\bnoc\b|consent", ("noc",)),
    (r"\brent(?:al)?\b|\blease\b|co-?working", ("agreement", "desk")),
    (r"deed|\bcoi\b|incorporation|constitution|llp agreement|\bmoa\b|registration certificate", ("deed", "coi", "trust", "constitution")),
    (r"authori[sz]ation|authority letter|resolution", ("authority", "authority_other", "resolution")),
    (r"electric|water bill|utility|property tax|tax receipt|khata|address proof|ownership|sale deed",
     ("own_proof", "landlord_proof", "owner_proof", "tenant_bill", "provider_proof", "late_proof")),
    (r"undertaking", ("undertaking",)),
    (r"death", ("death",)),
    (r"affidavit|legal heir", ("heir_affidavit",)),
    (r"\bsez\b|letter of approval", ("sez",)),
    (r"\bddo\b|disbursing", ("ddo",)),
)


def _words(v: str) -> str:
    return " ".join(re.sub(r"[_.\-]+", " ", v).split()).lower()


def _keys(name: str) -> set[str]:
    text = _words(name)
    return {k for words, keys in KINDS if re.search(words, text) for k in keys}


def _stem(filename: str) -> str:
    return filename.rsplit(".", 1)[0]


def is_aadhaar(label: str, filename: str) -> bool:
    return "aadhaar" in _keys(label) | _keys(_stem(filename))


def candidates(items: list[RegItem], label: str, filename: str) -> list[RegItem]:
    """The documents that it can be, by its name alone."""
    on = [i for i in items if not i.off]
    there, own = ([i for i in on if i.key.split(":")[0] in keys] for keys in (_keys(label), _keys(_stem(filename))))
    if there:
        return [i for i in there if i in own] or there
    alike = [i for i in on if fuzz.token_set_ratio(_words(label), _words(i.name)) >= 88]
    return alike or own


def _flat(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _whose(people: list[dict], filename: str, text: str) -> set[str]:
    """The people it is about: by a PAN on it, else by a name in the file's name, else by a name on it. In that order, as a card
    also shows the father's name, who may be a partner too."""
    people = [p for p in people if p["name"]]
    words = {p["id"]: {w for w in p["name"].lower().split() if len(w) > 2} for p in people}
    title = set(_words(_stem(filename)).split())

    def own(p: dict) -> set[str]:
        return words[p["id"]] - {w for k, v in words.items() if k != p["id"] for w in v}

    return ({p["id"] for p in people if p.get("pan") and p["pan"] in _flat(text)}
            or {p["id"] for p in people if own(p) & title}
            or {p["id"] for p in people if check.has(text, p["name"])})


def decide(items: list[RegItem], d: dict, label: str, filename: str, text: str) -> list[RegItem]:
    """Where it goes; empty when that isn't clear."""
    can = candidates(items, label, filename)
    if not can:
        return []
    there = _whose(d.get("people") or [], filename, text)
    mine = [i for i in can if i.person]
    if not mine:
        return can if len(can) == 1 else []
    hits = [i for i in mine if i.person in there]
    firm = [i for i in can if not i.person]
    if firm:  # the business's own PAN beside those of its people
        if (d.get("pan") and d["pan"] in _flat(text)) or (not there and any(check.has(text, x) for x in (d.get("legal_name"), d.get("trade_name")) if x)):
            hits = [*firm, *hits] if len(firm) == 1 else []
    if len(hits) == 1:
        return hits
    if hits:  # one scan with the cards of several people belongs to each of them; a photo is of one person
        return [] if any(i.photo for i in hits) else hits
    return can if len(can) == 1 and not there else []


# ---- from the tracker ------------------------------------------------------------------------------------------------
def rows_of(db: Session, r: Registration) -> list[RegTrackerFile]:
    return list(db.scalars(select(RegTrackerFile).where(RegTrackerFile.registration_id == r.id).order_by(RegTrackerFile.id)))


def held(db: Session, r: Registration, items: list[RegItem]) -> list[int]:
    """The files that must stay in the tracker: a person has ticked their document here, or the application is filed with them."""
    if r.closed_at:
        return []
    of = {i.id for i in items if i.status == "ok" or r.arn or r.gstin}
    return sorted(set(db.scalars(select(RegTrackerFile.tracker_id).join(RegFile, RegFile.tracker_file_id == RegTrackerFile.id).where(RegFile.item_id.in_(of or {0})))))


def arrive(db: Session, r: Registration, there: list[service.TrackerRegFileIn]) -> list[Job]:
    """What is attached there now. One removed there goes from here too, unless a person has ticked it. Those not tried yet are
    to be put in place; the caller starts the jobs."""
    have = {f.tracker_id: f for f in rows_of(db, r)}
    named = {x.id for x in there}
    items = service.items_of(db, r)
    stay = set(held(db, r, items))
    for f in [f for k, f in have.items() if k not in named and k not in stay]:
        for g in db.scalars(select(RegFile).where(RegFile.tracker_file_id == f.id)).all():
            service.drop(db, next(i for i in items if i.id == g.item_id), g)
        db.delete(f)
        db.flush()
    over = bool(r.arn or r.gstin or r.closed_at)
    for x in there:
        f = have.get(x.id)
        if f is None and not over and not db.scalar(select(RegTrackerFile.id).where(RegTrackerFile.firm_id == r.firm_id, RegTrackerFile.tracker_id == x.id)):
            db.add(RegTrackerFile(firm_id=r.firm_id, client_id=r.client_id, registration_id=r.id, tracker_id=x.id, label=x.label, filename=x.filename, size=x.size,
                                  key=encrypt(x.key), private=is_aadhaar(x.label, x.filename)))
        elif f is not None and decrypt(f.key) != x.key:
            f.key = encrypt(x.key)
    db.flush()
    return queue(db, r, [f for f in rows_of(db, r) if f.state == "new" and not f.tried]) if r.confirmed_at and not over else []


def queue(db: Session, r: Registration, rows: list[RegTrackerFile], user_id: int | None = None) -> list[Job]:
    """To be read and put in place. The caller starts the jobs after saving."""
    out = []
    for f in rows:
        j = Job(firm_id=r.firm_id, client_id=r.client_id, type="registration_sort", created_by=user_id, message="Queued")
        db.add(j)
        db.flush()
        f.job_id, f.state = j.id, "sorting"
        out.append(j)
    db.flush()
    return out


def place(db: Session, r: Registration, f: RegTrackerFile, items: list[RegItem], got=None, **by) -> list[RegFile]:
    """Puts it on the checklist. What was read already is checked against the answers here; else the caller has it read."""
    out = []
    for i in items:
        n = service.keep(db, i, f.filename, {"storage_key": None, "sha256": "", "size": f.size}, tracker_file_id=f.id, **by)
        if n:
            if got:
                n.found, n.state = check.check(i, r.details, f.filename, got[0], today(), got[1]), "ready"
            out.append(n)
    f.state = "placed"
    db.flush()
    return out


def sort(db: Session, f: RegTrackerFile) -> list[str]:
    """Reads one file and puts it in place, if that is clear. A document that a person has ticked is left alone."""
    from app.drafting import extract

    r = db.get(Registration, f.registration_id)
    items = service.items_of(db, r)
    f.state = "new"
    if not candidates(items, f.label, f.filename):
        f.tried = True
        return []
    data = source.data(db, f)
    read = extract.read(f.filename, data)
    f.tried = True
    to = decide(items, r.details, f.label, f.filename, read.text)
    if not to or any(i.status == "ok" for i in to):
        return []
    place(db, r, f, to, (data, read))
    return [i.name for i in to]


def shown(rows: list[RegTrackerFile], items: list[RegItem], inside: bool) -> list[dict]:
    """Those that wait for a person."""
    return [{"id": f.id, "filename": f.filename, "label": f.label, "size": f.size, "state": f.state, "locked": f.private and not inside, "at": f.created_at.isoformat(),
             "fits": [i.id for i in candidates(items, f.label, f.filename)]} for f in rows if f.state != "placed"]

