"""What has to be filed or done, and by when. The list of forms is here, with the rule behind each; a firm sets later last dates over it (RocRule).

The time limits were read on professional websites on 1 January 2027, not in the official text. Forms and rules says so to the staff."""

from __future__ import annotations

from datetime import date, timedelta

from app.roc.record import ALLOT_HOW, State, dmy, typed

FIRST_FY = 2025  # yearly forms are followed from FY 2025-26; older years belong to the firm's files
#  key: (form, what, for whom, when, the rule)
FORMS: dict[str, tuple[str, str, str, str, str]] = {
    "agm": ("AGM", "Annual general meeting", "Companies, not OPC", "By 30 September, or by 31 December for the first year", "Section 96"),
    "aoc4": ("AOC-4", "Financial statements", "Companies and OPC", "30 days after the AGM. OPC: 180 days after the year ends", "Section 137"),
    "mgt7": ("MGT-7 or MGT-7A", "Annual return. MGT-7A for a small company and an OPC", "Companies and OPC", "60 days after the AGM. OPC: 60 days after the 180 days", "Section 92"),
    "form11": ("Form 11", "Annual return", "LLP", "30 May", "LLP Act, section 35"),
    "form8": ("Form 8", "Accounts and solvency", "LLP", "30 October", "LLP Act, section 34"),
    "inc20a": ("INC-20A", "Beginning of business", "New companies and OPC", "180 days after incorporation", "Section 10A"),
    "adt1": ("ADT-1", "Auditor appointed", "Companies and OPC", "15 days", "Section 139"),
    "dir12": ("DIR-12", "Director or manager joins, changes post or leaves", "Companies and OPC", "30 days", "Section 170"),
    "inc22": ("INC-22", "Registered office changed", "Companies and OPC", "30 days", "Section 12"),
    "pas3": ("PAS-3", "Shares allotted", "Companies and OPC", "30 days. Private placement: 15 days", "Sections 39 and 42"),
    "mgt14": ("MGT-14", "Special resolution, or consent of a class of shareholders", "Companies", "30 days", "Section 117"),
    "sh7": ("SH-7", "Authorised capital changed", "Companies and OPC", "30 days", "Section 64"),
    "chg1": ("CHG-1", "Charge created or changed", "Companies and OPC", "30 days", "Sections 77 and 79"),
    "chg4": ("CHG-4", "Charge paid off", "Companies and OPC", "30 days", "Section 82"),
    "ben2": ("BEN-2", "Significant beneficial owner", "Companies", "30 days after the declaration", "Section 90"),
    "form3": ("Form 3", "LLP agreement changed", "LLP", "30 days", "LLP Act, section 23"),
    "form4": ("Form 4", "Partner joins, leaves or changes post", "LLP", "30 days", "LLP Act, section 25"),
    "form4d": ("Form 4D", "Declaration of beneficial interest", "LLP", "30 days after the declaration", "LLP Rules, rule 22B"),
    "form15": ("Form 15", "Registered office changed", "LLP", "30 days", "LLP Act, section 13"),
    "entry": ("Entry in the register", "A transfer, an allotment or a change of partners", "All", "7 days after the Board approves it. LLP: 7 days after the change", "Companies (Management and Administration) Rules, rule 5; LLP Rules, rule 22A"),
    "certs": ("Share certificates", "Given to the new holder", "Companies and OPC", "1 month after SH-4 reaches the company. Allotment: 2 months", "Section 56"),
}
LATER = {  # last dates without extra fee, by circular
    "aoc4": {"2025-26": {"on": "2027-01-31", "source": "MCA General Circular 07/2026 of 30 December 2026"}},
    "mgt7": {"2025-26": {"on": "2027-01-31", "source": "MCA General Circular 05/2026 of 24 October 2026"}},
}
YEARLY = ("agm", "aoc4", "mgt7", "form11", "form8")
CHECKED = {"on": "2027-01-01"}


def fy(start: int) -> str:
    return f"{start}-{(start + 1) % 100:02d}"


def fy_of(d: date) -> int:
    return d.year if d.month >= 4 else d.year - 1


def first_fy(incorporated: date) -> int:
    """A company formed in January to March closes its first books in the next year."""
    return fy_of(incorporated) + (1 if incorporated.month <= 3 else 0)


def _month(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    last = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


def last_dates(firm: dict[str, dict]) -> dict[str, dict]:
    return {k: {**LATER.get(k, {}), **((firm.get(k) or {}).get("later") or {})} for k in YEARLY}


def dues(s: State, events: list, kind: str, small: bool, incorporated: date, done: dict[str, dict], firm: dict[str, dict], today: date) -> list[dict]:
    """Everything with a date, the earliest first. kind: the entity type. done: {key: {on, srn, by}}."""
    out, later = [], last_dates(firm)

    def add(key: str, rule: str, by: date, what: str, form: str | None = None, usual: bool = True, event: int | None = None) -> None:
        d = done.get(key)
        out.append({"key": key, "rule": rule, "form": form or FORMS[rule][0], "what": what, "by": by, "usual": usual, "event": event, "done": d, "state": "done" if d else "overdue" if by < today else "soon" if by <= today + timedelta(days=30) else "later"})

    agms = {m["fy"]: m["on"] for m in s.meetings if m["type"] == "AGM"}
    for y in range(max(FIRST_FY, first_fy(incorporated)), fy_of(today) + 1):
        name, end, first = fy(y), date(y + 1, 3, 31), y == first_fy(incorporated)

        def yearly(rule: str, by: date, form: str | None = None) -> None:
            x = later[rule].get(name)
            to = date.fromisoformat(x["on"]) if x else by
            add(f"{rule}:{name}", rule, max(by, to), f"FY {name}", form, to <= by)

        if kind == "llp":
            yearly("form11", date(y + 1, 5, 30))
            yearly("form8", date(y + 1, 10, 30))
            continue
        if kind == "opc":
            held = end + timedelta(days=180)
            yearly("aoc4", held)
        else:
            last = date(y + 1, 12, 31) if first else date(y + 1, 9, 30)
            held = agms.get(name, last)
            if name not in agms and last >= today:
                yearly("agm", last)
            yearly("aoc4", held + timedelta(days=30))
        yearly("mgt7", held + timedelta(days=60), "MGT-7A" if small or kind == "opc" else "MGT-7")
    if kind != "llp" and incorporated >= date(2018, 11, 2) and (today - incorporated).days < 365:
        add("inc20a", "inc20a", incorporated + timedelta(days=180), "Beginning of business")

    for e in events:
        if e.cancelled_at is not None or e.source != "app":
            continue
        if e.confirmed_at is not None and (e.confirmed_at.date() - e.on).days > 365:
            continue  # old history typed in to complete the record, not something to file now
        d, n = typed(e.kind, e.data), timedelta
        if e.confirmed_at is None:
            if e.kind in ("transfer", "allot", "terms"):
                add(f"entry:{e.id}", "entry", e.on + n(7), {"transfer": "Transfer", "allot": "Allotment", "terms": "Change of partners"}[e.kind] + f" of {dmy(e.on)} is not confirmed yet", event=e.id)
            continue

        def after(rule: str, days: int, what: str) -> None:
            add(f"{rule}:{e.id}", rule, e.on + timedelta(days=days), what, event=e.id)

        on = dmy(e.on)
        if e.kind == "allot" and d.how not in ("subscribed", "opening"):
            after("pas3", 15 if d.how == "private" else 30, f"{ALLOT_HOW[d.how]} of {on}")
        if e.kind == "allot" and d.how != "opening" and not d.demat:
            add(f"certs:{e.id}", "certs", _month(e.on, 2), f"Allotment of {on}", event=e.id)
        elif e.kind == "transfer" and not d.demat:
            add(f"certs:{e.id}", "certs", _month(d.sh4_received or e.on, 1), f"Transfer of {on}", event=e.id)
        elif e.kind in ("reissue", "restore") and not d.demat:
            add(f"certs:{e.id}", "certs", _month(e.on, 1), f"{'Forfeited shares re-issued' if e.kind == 'reissue' else 'Forfeiture cancelled'} on {on}", event=e.id)
        elif e.kind == "capital" and e.on > incorporated:
            after("sh7", 30, f"Change of {on}")
        elif e.kind == "director_out" and d.told_on and e.on > incorporated:  # rule 15: 30 days from the receipt of the letter, and not before the office ends
            add(f"dir12:{e.id}", "dir12", max(e.on, d.told_on + timedelta(days=30)), f"Change of {on}", event=e.id)
        elif e.kind in ("director_in", "director_out") and e.on > incorporated:
            after("dir12", 30, f"Change of {on}")
        elif e.kind == "resolution":
            after("mgt14", 30, d.title)
        elif e.kind == "auditor" and kind != "llp":
            after("adt1", 15, d.name)
        elif e.kind == "office" and e.on > incorporated:
            after("form15" if kind == "llp" else "inc22", 30, f"Change of {on}")
        elif e.kind in ("charge", "charge_change") and kind != "llp":
            after("chg1", 30, f"Charge of {on}" if e.kind == "charge" else f"Change of {on}")
        elif e.kind == "charge_paid" and kind != "llp":
            after("chg4", 30, f"Paid off on {on}")
        elif e.kind in ("sbo", "sbo_out"):
            after("ben2", 30, f"Declaration of {on}" if e.kind == "sbo" else f"Change of {on}")
        elif e.kind == "declared":
            after("form4d", 30, f"Declaration of {on}")
        elif e.kind == "terms" and e.on > incorporated:
            after("form3", 30, f"Change of {on}")
            was = replay_partners(events, e)
            now = {(r.who, r.designated) for r in d.rows}
            if was is not None and was != now:
                after("form4", 30, f"Change of {on}")
    return sorted(out, key=lambda x: (x["done"] is not None, x["by"], x["key"]))


def replay_partners(events: list, e) -> set | None:
    """Who the partners were just before this change, and who was designated. None for the first one."""
    before = [x for x in events if x.kind == "terms" and x.cancelled_at is None and x.confirmed_at is not None and (x.on, x.pos or 0) < (e.on, e.pos or 0)]
    if not before:
        return None
    last = max(before, key=lambda x: (x.on, x.pos or 0))
    return {(r.who, r.designated) for r in typed("terms", last.data).rows}
