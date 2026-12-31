"""What the app can tell from a file: names, numbers, address and date against the answers. It only suggests; a person decides."""

from __future__ import annotations

import io
import re
from datetime import date
from pathlib import Path

from rapidfuzz import fuzz

from app.registration import form

PICTURES = (".jpg", ".jpeg", ".png")
OLD = 62  # days after which a bill is worth a second look
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def _norm(v: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", v.casefold()))


def has(text: str, name: str) -> bool:
    """The name is there, allowing for a scan's misreadings and for M/s, Shri and the like in front."""
    want, have = _norm(name), _norm(text)
    if not want or not have:
        return False
    if f" {want} " in f" {have} ":
        return True
    if len(want) < 6:
        return False
    if fuzz.partial_ratio(want, have) >= 90:
        return True
    words = want.split()  # another order, as in KUMAR ANIL
    return len(words) > 1 and all(len(w) < 2 or f" {w} " in f" {have} " for w in words)


def _dates(text: str) -> list[date]:
    out = []
    for m in re.finditer(r"\b(\d{1,2})[-/. ](\d{1,2}|[A-Za-z]{3,9})[-/. ,]{1,2}(\d{4}|\d{2})\b", text):
        d, mo, y = m.groups()
        month = int(mo) if mo.isdigit() else MONTHS.get(mo[:3].lower(), 0)
        try:
            out.append(date(int(y) + (2000 if len(y) == 2 else 0), month, int(d)))
        except ValueError:
            pass
    return out


def _address_lines(text: str, pin: str) -> str:
    """The part of the paper that looks like its address, for comparing side by side."""
    rows = [" ".join(x.split()) for x in text.splitlines() if x.strip()]
    pins = [i for i, x in enumerate(rows) if re.search(r"\b[1-9]\d{2} ?\d{3}\b", x)]
    at = next((i for i in pins if pin and pin in rows[i].replace(" ", "")), pins[0] if pins else None)
    if at is None:
        at = next((i for i, x in enumerate(rows) if re.search(r"\baddress\b", x, re.I)), None)
        return " / ".join(rows[at:at + 4])[:400] if at is not None else ""
    return " / ".join(rows[max(0, at - 3):at + 1])[:400]


def _photo(data: bytes, text: str) -> list[dict]:
    from PIL import Image, ImageOps

    from app.registration.fit import picture

    try:
        with Image.open(io.BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:  # noqa: BLE001
        return [_no("The picture could not be opened")]
    out = []
    w, h = im.size
    if min(w, h) < 200:
        out.append(_no(f"Too small to be clear ({w} x {h})"))
    if w > h * 1.05:
        out.append(_no("Lying on its side or not a portrait"))
    s = im.resize((64, 64)).convert("HSV").getchannel("S")
    if sum(s.tobytes()) / 4096 < 14:
        out.append(_no("Looks black and white. A colour photo is needed."))
    if sum(ch.isalnum() for ch in text) >= 12:
        out.append(_no("There is writing on it. It may be cut from an ID card."))
    if not out:
        out.append(_yes("Upright, in colour, no writing on it"))
    out.append({"ok": None, "text": f"{max(1, len(picture(data, 100)) // 1024)} KB for the portal"})
    return out


def _yes(t: str) -> dict:
    return {"ok": True, "text": t}


def _no(t: str) -> dict:
    return {"ok": False, "text": t}


def check(item, d: dict, filename: str, data: bytes, today: date, read=None) -> dict:
    """{"lines": [{ok, text}], "say": ok|look|none, "address": what the paper says}. Nothing else of the text is kept."""
    from app.drafting import extract

    r = read or extract.read(filename, data)
    text = r.text
    if item.photo:
        if Path(filename).suffix.lower() not in PICTURES:
            return _done([_no("Send the photo as a picture (JPG or PNG), not as a document")])
        return _done(_photo(data, text))
    if not text:
        return _done([_no(r.warning or "Nothing could be read in it")])
    lines, there, flat = [], "", re.sub(r"[^A-Z0-9]", "", text.upper())
    look = item.look or []
    person = next((p for p in d["people"] if p["id"] == item.person), None)

    def name(value: str, what: str) -> None:
        if value:
            lines.append(_yes(f"{what} matches") if has(text, value) else _no(f'{what} "{value}" was not found on it'))

    if "entity_name" in look:
        own = [x for x in (d["legal_name"], d["trade_name"]) if x]
        if d["entity"] == "proprietor":
            own += [p["name"] for p in form.members(d)]
        if own:
            lines.append(_yes("Name of the business matches") if any(has(text, x) for x in own) else _no(f'The name "{own[0]}" was not found on it'))
    if "person_name" in look and person:
        name(person["name"], "Name")
    if "owner_name" in look:
        for x in re.split(r"\s*(?:,|&|\band\b)\s*", d["owner_name"]):
            name(x, "Owner's name")
    if "people" in look:
        who = [p["name"] for p in d["people"] if p["name"]]
        lost = [x for x in who if not has(text, x)]
        if who:
            lines.append(_no(f"Not found on it: {', '.join(lost)}") if lost else _yes(f"All {len(who)} names are on it" if len(who) > 1 else "Name matches"))
    for key, want, what in (("pan", d["pan"], "PAN"), ("person_pan", person["pan"] if person else "", "PAN"), ("cin", d["cin"], "Number")):
        if key not in look:
            continue
        seen = form.PAN.findall(flat) if "pan" in key else []
        if want and want in flat:
            lines.append(_yes(f"{what} matches"))
        elif want:
            lines.append(_no(f"{what} on it is {seen[0]}, the form says {want}" if seen else f"{what} {want} could not be read on it"))
        elif seen:
            lines.append({"ok": None, "text": f"PAN on it is {seen[0]}. Not filled in Details yet."})
    if "ifsc" in look:
        m = re.search(r"[A-Z]{4}0[A-Z0-9]{6}", text.upper())
        lines.append(_yes(f"IFSC {m.group()}") if m else _no("No IFSC was found on it"))
    if "address" in look:
        a = d["address"]
        there = _address_lines(text, a["pin"])
        pins = re.findall(r"\b[1-9]\d{2} ?\d{3}\b", text)
        lost = [x for x in (a["unit"], a["building"], a["road"], a["locality"]) if x and not _part(text, x)]
        if a["pin"] and a["pin"] not in [p.replace(" ", "") for p in pins]:
            lost.append(f"PIN code {a['pin']}")
        if a["pin"] or lost:
            lines.append(_no(f"Address differs. Not found on it: {', '.join(lost)}") if lost else _yes("Address matches"))
    if "date" in look:
        past = [x for x in _dates(text) if date(2000, 1, 1) <= x <= today]
        if past:
            new = max(past)
            lines.append(_no(f"Its latest date is {new:%d-%m-%Y}. Ask for the latest one.") if (today - new).days > OLD else _yes(f"Dated {new:%d-%m-%Y}"))
        else:
            lines.append({"ok": None, "text": "No date could be read. See that it is the latest one."})
    if r.scanned:
        lines.append({"ok": None, "text": "This is a scan or photo, so small letters can be misread"})
    if r.warning:
        lines.append({"ok": None, "text": r.warning[:200]})
    if not lines:
        lines.append({"ok": None, "text": "It can be opened and read"})
    return _done(lines, there)


def _part(text: str, want: str) -> bool:
    """A part of an address. Numbers must be there as they are, since 2nd Main and 3rd Main look nearly the same."""
    have = f" {_norm(text)} "
    words = _norm(re.sub(r"\b(?:no|number|door|flat|shop)\b\.?", " ", want, flags=re.I)).split()
    return all(f" {w} " in have if any(c.isdigit() for c in w) or len(w) < 5 else fuzz.partial_ratio(w, have) >= 85 for w in words)


def _done(lines: list[dict], address: str = "") -> dict:
    say = "look" if any(x["ok"] is False for x in lines) else "ok" if any(x["ok"] for x in lines) else "none"
    return {"lines": lines, "say": say, "address": address}
