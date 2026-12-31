"""The list of documents by type of entity, for the client, before anything else is answered. From the firm's own rules, like every
other list here. What isn't decided yet is said in words: each director, or the papers for each kind of place."""

from __future__ import annotations

from datetime import date
from html import escape

from pydantic import BaseModel, Field

from app.registration import form, rules


class PersonIn(BaseModel):
    name: str = Field(max_length=300)
    signs: bool = False


class OutlineIn(BaseModel):
    """None for the entity, type or place: as answered in the registration, if it is. Empty: not decided."""
    name: str = Field(min_length=1, max_length=300)
    firm: str = Field("", max_length=200)
    entity_name: str = Field("", max_length=80)  # as the tracker calls it
    registration: int | None = None  # the tracker's number of it
    entity: str | None = Field(None, max_length=20)
    reg_type: str | None = Field(None, max_length=20)
    place: str | None = Field(None, max_length=30)
    people: list[PersonIn] = Field(default_factory=list, max_length=30)


def _one(r: dict, d: dict, who: str | None) -> dict:
    kinds = f" ({' or '.join(form.TYPES[t] for t in r['types'])} only)" if r["types"] and not d["reg_type"] else ""
    name = rules.name_of(r, d, {"name": who} if who else None) + kinds
    return {"name": name.replace(", signed", "") if r["paper"] else name, "help": r["help"], "must": r["must"], "paper": bool(r["paper"])}


def _who(r: dict, d: dict) -> list[str | None]:
    if r["each"] == "once":
        return [None]
    role = form.MEMBER[d["entity"]]
    word = role if role == "Karta" else role.lower()
    single = d["entity"] in ("proprietor", "huf", "opc", "government")
    s = form.signatory(d)
    if r["each"] == "signatory":
        return [s["name"] if s else f"the {word}" if single else "the person who signs"]
    names = [p["name"] for p in (d["people"] if r["each"] == "person" else form.members(d))]
    return names or [f"the {word}" if single else f"each {word}"]


def outline(items: list[dict], d: dict, on: date) -> list[dict]:
    """In parts: what is always needed, the papers of the place, and what the firm prepares for signature."""
    main, sign, place = [], [], form.place(d) if d["premises"] else ""
    places: dict[str, list[dict]] = {p: [] for p in ([place] if place else form.PLACES)}
    for r in items:
        # what depends on something not decided is asked as if it applied
        open_type = {**d, "reg_type": d["reg_type"] or (r["types"][0] if r["types"] else "")}
        for p in ([None] if not r["places"] else [x for x in places if x in r["places"]]):
            kind, _, agreement = (p or "").partition("_")
            if not rules.applies(r, {**open_type, "premises": kind, "agreement": agreement}, on):
                continue
            for who in _who(r, d):
                x = _one(r, d, who)
                (places[p] if p and not (place and x["paper"]) else sign if x["paper"] else main).append(x)
    out = [{"kind": "main", "title": "Documents", "note": "", "items": main}]
    if place:
        out.append({"kind": "place", "title": f"Place of business: {form.PLACES[place]}", "note": "", "items": places[place]})
    else:
        out.append({"kind": "places", "title": "Place of business", "note": "Only the papers for your kind of place are needed.",
                    "sets": [{"title": form.PLACES[p], "items": v} for p, v in places.items() if v]})
    out.append({"kind": "sign", "title": "We will prepare these for your signature", "note": "Please send back a clear scan of each, signed.", "items": sign})
    return [g for g in out if g.get("items") or g.get("sets")]


def _later(x: dict) -> str:
    return "" if x["must"] else " (can come later)"


def text(name: str, firm: str, d: dict, groups: list[dict], basis: str) -> str:
    """The message. WhatsApp shows *this* in bold; the tracker takes the stars out for email."""
    out, n = ["Dear Sir / Madam,", "", f"For the GST registration of {name} ({form.ENTITIES[d['entity']]}), please send us these documents:"], 0
    for g in groups:
        if g["kind"] != "main":
            out += ["", f"*{g['title']}*"]
        if g["note"]:
            out.append(g["note"])
        out.append("")
        for s in g.get("sets", []):
            papers = "; ".join(x["name"] + (" (we prepare it, the owner signs)" if x["paper"] and "consent" in x["name"].lower() else " (we prepare it, you sign)" if x["paper"] else "") for x in s["items"])
            out.append(f"- *{s['title']}*: {papers}")
        for x in g.get("items", []):
            n += 1
            out.append(f"{n}. {x['name']}{_later(x)}" + (f"\n    {x['help']}" if x["help"] else ""))
    if any(g["kind"] == "places" for g in groups):
        out += ["", f"An ownership paper is {rules.OWNERSHIP[0].lower()}{rules.OWNERSHIP[1:].replace(':', ' of these:', 1)}."]
    out += ["", "Photos as JPG. All other papers as PDF or clear photos, every page complete.", f"This list is as per {basis}."]
    return "\n".join(out + (["", "Regards,", firm] if firm else []))


def html(name: str, firm: str, d: dict, groups: list[dict], basis: str, on: date) -> str:
    e = lambda s: escape(s, quote=False)  # noqa: E731
    kind = ", ".join(x for x in (form.ENTITIES[d["entity"]], form.TYPES.get(d["reg_type"])) if x)
    out, n = [f"<h3>Documents for GST registration</h3><p><b>{e(name)}</b><br>{e(kind)}</p><p>List of {form.dmy(on)}, as per {e(basis)}.</p>"], 0
    for g in groups:
        if g["kind"] != "main":
            out.append(f"<p><b>{e(g['title'])}</b>" + (f"<br>{e(g['note'])}" if g["note"] else "") + "</p>")
        if g.get("sets"):
            rows = "".join(f"<tr><td>{e(s['title'])}</td><td>" + "<br>".join(f"<b>{e(x['name'])}</b>" + (f"<br>{e(x['help'])}" if x["help"] else "") for x in s["items"]) + "</td></tr>" for s in g["sets"])
            out.append(f"<table><tr><th>If the place is</th><th>Papers</th></tr>{rows}</table>")
            continue
        rows = ""
        for x in g["items"]:
            n += 1
            rows += f"<tr><td>{n}</td><td><b>{e(x['name'])}</b>{'<br>' + e(x['help']) if x['help'] else ''}</td><td>{'Needed' if x['must'] else 'Can come later'}</td></tr>"
        out.append(f"<table><tr><th>No.</th><th>Document</th><th>When</th></tr>{rows}</table>")
    out.append(f"<p>Photos as JPG. All other papers as PDF or clear photos, every page complete." + (f"<br>{e(firm)}" if firm else "") + "</p>")
    return "".join(out)
