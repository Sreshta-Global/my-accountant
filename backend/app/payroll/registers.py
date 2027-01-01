"""The registers and forms of the Karnataka Shops and Commercial Establishments Rules, 1963, filled from Payroll and Leave.

Form T (muster roll and wages, rule 24(9-B)), F and H (leave, rules 8 and 9), P (weekly holiday, 24(4)), Q (appointment order, 24(9-A)) and U (annual return, 24(9-C))."""

from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction as F

from app.models import PayEmployee
from app.payroll import engine as g
from app.payroll import leave as lv

STATE = "Karnataka"
DEFAULTS = {"law": "shops", "hours": 8, "employer": "", "employer_address": "", "files": {}, "board": None, "returns": {}}
HAND = ("P", "A", "½A", "WO", "H")  # what can be marked by hand; leave comes from Leave
BASIC = {"P": "Present", "A": "Absent", "½A": "Half day absent", "WO": "Weekly off", "H": "Holiday", "LP": "Loss of pay", "LW": "Loss of pay waived", "-": "Not in service"}
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


# ---- day by day -----------------------------------------------------------------------------------------------------------
def codes(types: dict) -> dict[int, str]:
    """A short code for each type of leave: the first letters of its words, never one that is used already."""
    out: dict[int, str] = {}
    for i, t in types.items():
        words = [w for w in t.name.replace("-", " ").split() if w.lower() not in ("and", "of", "the", "or", "for", "with") and w[0].isalnum()]
        base = ("".join(w[0] for w in words) if len(words) > 1 else t.name[:2]).upper()[:3] or "L"
        code, n = base, 2
        while code in BASIC or code in out.values():
            code, n = f"{base[:2]}{n}", n + 1
        out[i] = code
    return out


def worked(code: str) -> float:
    return .5 if code.startswith("½") else 1 if code == "P" else 0


def _leave_days(b: lv.Book, xs: list[tuple], code: dict[int, str]) -> dict[date, str]:
    """{day: code} for the leave of one person. Half a day of leave is half a day worked, unless the other half is leave too."""
    parts: dict[date, list[tuple[str, F]]] = {}
    for x, m in xs:
        span = [x.start + timedelta(days=i) for i in range((x.end - x.start).days + 1)]
        on = span if b.rule(x.type_id)["all_days"] else [d for d in span if b.works(d)]
        if F(x.days) > len(on):
            on = span
        pots = [[c, F(n)] for c, n in ((code[x.type_id], m["paid"]), (code.get(x.also_id, ""), m["also"]), ("LP", m["lop"]), ("LW", m["waived"])) if n]
        for d in on:
            room = F(1)
            while room and pots:
                n = min(room, pots[0][1])
                parts.setdefault(d, []).append((pots[0][0], n))
                room, pots[0][1] = room - n, pots[0][1] - n
                if not pots[0][1]:
                    pots.pop(0)
    out = {}
    for d, got in parts.items():
        names = list(dict.fromkeys(c for c, _ in got))
        out[d] = ("½" if sum(n for _, n in got) < 1 else "") + "/".join(names)
    return out


def grid(b: lv.Book, people: list[PayEmployee], month: date, marks: dict) -> dict[int, dict]:
    """{employee id: {days: [code], fixed: [is it from Leave or outside service]}}. Everyone is present unless something says otherwise."""
    first, last = g.ends(month)
    span = [first + timedelta(days=i) for i in range(last.day)]
    code, out = codes(b.types), {}
    for e in people:
        here = [(x, m) for x, m in lv.walk(b, e, month)[1].items() if x.start.replace(day=1) == month] if b.types and month >= b.start else []
        away, own = _leave_days(b, here, code), marks.get(str(e.id), {})
        days, fixed = [], []
        for d in span:
            gone = d < e.joined or (e.left is not None and d > e.left)
            usual = "P" if b.works(d) else "WO" if (d.weekday() in b.weekly or d not in b.holidays) else "H"
            days.append("-" if gone else away.get(d) or (own.get(str(d.day)) if own.get(str(d.day)) in HAND else None) or usual)
            fixed.append(gone or d in away)
        out[e.id] = {"days": days, "fixed": fixed}
    return out


def same(a: dict, b: dict) -> bool:
    """Is a confirmed month still true? Only leave and service count: a holiday or weekly off changed later doesn't undo an old month."""
    kind = lambda c: c if c == "-" else ("" if c in HAND else ("L", worked(c), "LP" in c))  # noqa: E731
    return a.keys() == b.keys() and all([kind(x) for x in a[k]] == [kind(y) for y in b[k]] for k in a)


def legend(rows: list[list[str]], types: dict) -> list[tuple[str, str]]:
    used = {c for r in rows for cell in r for c in cell.lstrip("½").split("/")} | ({"½A"} if any("½A" in r for r in rows) else set())
    names = {**BASIC, **{c: types[i].name for i, c in codes(types).items()}}
    half = any(cell.startswith("½") and cell != "½A" for r in rows for cell in r)
    return [(c, n) for c, n in names.items() if c in used] + ([("½", "Half day worked, with half a day of the leave shown")] if half else [])


# ---- Form T --------------------------------------------------------------------------------------------------------------------
EARNED = [("basic", "Basic"), ("da", "DA or VDA"), ("hra", "HRA"), ("conveyance", "Conveyance"), ("medical", "Medical allowance"), ("att_bonus", "Attendance bonus"), ("special", "Special allowance"),
          ("nfh", "NFH"), ("maternity", "Maternity benefit"), ("others", "Others"), ("subsistence", "Subsistence allowance"), ("total", "Total")]
CUTS = [("esi", "ESI"), ("pf", "PF"), ("pt", "PT"), ("tds", "Income tax (TDS)"), ("society", "Society"), ("insurance", "Insurance"), ("advance", "Salary advance"), ("fines", "Fines"), ("damages", "Damages or loss"),
        ("other_cuts", "Others"), ("cut", "Total")]


def form_t(rows: list[dict], now: dict[int, PayEmployee], days: dict[str, list[str]], overtime: dict, hours: float) -> list[dict]:
    """A row for each employee, from the approved month. Parts the form has no column for go to Others, so the totals agree with the salary."""
    out = []
    for n, r in enumerate(rows, 1):
        p, d = r["person"], days.get(str(r["employee_id"]), [])
        live = (now[r["employee_id"]].data or {}) if r["employee_id"] in now else {}
        v = dict.fromkeys([k for k, _ in EARNED + CUTS], 0)
        for x in r["earnings"]:
            v[x["kind"] if x["kind"] in ("basic", "da", "hra", "conveyance", "special") else "others"] += x["amount"]
        v |= {"total": r["gross"], "esi": r["esi"], "pf": r["pf"], "pt": r["pt"], "tds": r["tds"], "advance": r["loan"], "other_cuts": r["lwf"], "cut": r["deductions"]}
        on = sum(worked(c) for c in d)
        out.append({"n": n, "name": p["name"], "code": p["code"], "father": p.get("father") or live.get("father") or "", "sex": p.get("gender") or live.get("gender") or "", "designation": p.get("designation") or "",
                    "joined": p["joined"], "esi_no": (p.get("esi_no") or "") if r["esi_covered"] else "", "uan": p.get("uan") or "", "fixed": r["full"], "days": d, "worked": on,
                    "hours": on * hours + float(overtime.get(str(r["employee_id"])) or 0), **v, "net": r["net"], "mode": "Bank" if p.get("pay_by", "bank") == "bank" else "Cash or cheque"})
    return out


# ---- Forms F and H ----------------------------------------------------------------------------------------------------------------
def leave_page(b: lv.Book, e: PayEmployee, when: date, paid_on: dict[date, str], cost) -> dict:
    """One person's leave in the leave year of `when`, up to that month."""
    trail: list[dict] = []
    now, met = lv.walk(b, e, when, None, trail)
    year = b.year_of(when)
    trail = [t for t in trail if t["month"] >= year]
    with_days = [t for t in b.types if b.rule(t)["how"] != "none"]
    earned = [t for t in with_days if b.rule(t)["how"] == "worked"] or [t for t in with_days if b.rule(t)["carry"]]
    parts = []
    for t in earned:
        rule, rows, run = b.rule(t), [], None
        for m in trail:
            first, last = g.ends(m["month"])
            if run is None:
                run = m["opened"][t]
                rows.append({"what": f"Balance on {max(first, e.joined):%d-%m-%Y}", "credit": run})
            elif m["opened"][t] != run:
                rows.append({"what": "Given" if m["opened"][t] > run else "Taken away", "earned": m["opened"][t] - run, "credit": m["opened"][t]})
                run = m["opened"][t]
            for x, how in met.items():
                n = (how["paid"] if x.type_id == t else 0) + (how["also"] if x.also_id == t else 0)
                if x.start.replace(day=1) == m["month"] and n:
                    run -= n
                    rows.append({"from": x.start, "to": x.end, "taken": n, "back": run, "paid_on": paid_on.get(m["month"]), "amount": cost(e, n, m["month"])})
            got = m["worked"] / rule["per"] if rule["how"] == "worked" else F(0)
            run += got
            rows.append({"start": max(first, e.joined), "end": min(last, e.left or last), "worked": m["worked"], "earned": got, "credit": run})
        parts.append({"name": b.types[t].name, "rows": rows})
    label = f"{year.year}" if b.year_start == 1 else f"{year.year}-{(year.year + 1) % 100:02d}"
    rest = [{"name": b.types[t].name, "year": label, "credit": now[t]["given"], "taken": now[t]["taken"], "left": now[t]["left"]} for t in with_days if t not in earned and (now[t]["given"] or now[t]["taken"])]
    return {"earned": parts, "other": rest}


# ---- what is missing --------------------------------------------------------------------------------------------------------------
NEEDS = {"T": ("father", "gender", "designation"), "F": ("father",), "H": ("father", "address"), "Q": ("father", "dob", "address", "designation")}
WORDS = {"father": "father's or husband's name", "gender": "gender", "designation": "designation", "address": "address", "dob": "date of birth"}


def lacks(e: PayEmployee, form: str | None = None) -> list[str]:
    need = NEEDS[form] if form else tuple(WORDS)
    return [k for k in need if not (e.data or {}).get(k)]


# ---- Form U -----------------------------------------------------------------------------------------------------------------------------
RETURN = [
    ("The establishment", [("nature", "Nature of business", "text"), ("registered_office", "Registered or head office", "text"), ("phone", "Telephone", "text"), ("email", "Email", "text")]),
    ("Manager or person in charge", [("manager", "Name", "text"), ("manager_post", "Designation", "text"), ("manager_address", "Address", "text"), ("manager_phone", "Mobile or telephone", "text"), ("manager_email", "Email", "text")]),
    ("Employment that ended", [("discharged", "Discharged", "number"), ("dismissed", "Dismissed", "number"), ("terminated", "Terminated", "number"), ("retrenched", "Retrenched", "number"), ("resigned", "Resigned", "number"),
                               ("retired", "Retired", "number"), ("suspended", "Suspended", "number"), ("subsistence", "Subsistence allowance paid ₹", "number"), ("compensation", "Compensation paid ₹", "number")]),
    ("Welfare", [("canteen", "Canteen", "yesno"), ("creche", "Creche", "yesno"), ("rest_room", "Rest room and lunch room", "yesno"), ("transport", "Transport", "yesno")]),
    ("Maternity", [("mat_160", "Women who worked 160 days in the 12 months before delivery", "number"), ("mat_out", "Women discharged or dismissed in the 12 months", "number"), ("mat_care", "Women given free care before and after delivery", "number"),
                   ("mat_died", "Women who died, before or after delivery", "number"), ("mat_asked", "Women who asked for leave", "number"), ("mat_given", "Leave given", "number"), ("mat_refused", "Leave refused", "number"),
                   ("mat_claims", "Claims received", "number"), ("mat_claims_no", "Claims refused", "number"), ("mat_paid", "Maternity benefit paid ₹", "number")]),
    ("Leave paid in money", [("el_cash_n", "Employees paid instead of earned leave", "number"), ("el_cash", "Amount paid ₹", "number")]),
    ("Cut from wages in the year", [("fines", "Fines ₹", "number"), ("damage", "Damage or loss ₹", "number"), ("breach", "Breach of contract ₹", "number"), ("other_cut", "Others ₹", "number"), ("cut_n", "Employees involved", "number")]),
    ("Contract workers", [("contractors", "Names and addresses of contractors, period and nature of work", "text"), ("contract_n", "Contract workers", "number"), ("contract_days", "Days worked by them", "number")]),
]
BEFORE = [("before_men_days", "Days worked by men"), ("before_women_days", "Days worked by women"), ("before_men_hours", "Hours worked by men"), ("before_women_hours", "Hours worked by women"), ("before_wages", "Wages paid ₹")]
KEYS = {k: kind for _, fs in RETURN for k, _, kind in fs} | {k: "number" for k, _ in BEFORE}


def sex(e: PayEmployee) -> str:
    return {"M": "men", "F": "women"}.get((e.data or {}).get("gender") or "", "unknown")


def annual(year: int, people: list[PayEmployee], book: lv.Book | None, seen: dict[date, tuple[dict, dict]], wages: dict[date, dict[int, int]], typed: dict, hours: float, until: date) -> dict:
    """What the return asks that Payroll knows. seen: confirmed months {month: (days, overtime)}; wages: approved months {month: {employee id: pay}}."""
    a, z = date(year, 1, 1), date(year, 12, 31)
    there = [e for e in people if e.joined <= z and (e.left is None or e.left >= a)]
    v: dict = {"start": sum(e.joined <= a and (e.left is None or e.left >= a) for e in people), "end": sum(e.joined <= z and (e.left is None or e.left > z) for e in people), "left": sum(e.left is not None and a <= e.left <= z for e in people)}
    who = {e.id: sex(e) for e in there}
    for s in ("men", "women", "unknown"):
        v[s] = sum(x == s for x in who.values())
        d = sum(worked(c) for days, _ in seen.values() for i, row in days.items() if who.get(int(i)) == s for c in row)
        ot = sum(float(h or 0) for _, over in seen.values() for i, h in over.items() if who.get(int(i)) == s)
        v[f"{s}_days"], v[f"{s}_hours"] = d + float(typed.get(f"before_{s}_days") or 0), d * hours + ot + float(typed.get(f"before_{s}_hours") or 0)
    v["wages"] = sum(sum(w.get(e.id, 0) for e in there) for w in wages.values()) + float(typed.get("before_wages") or 0)
    for kind in ("el", "sl"):
        for s in ("men", "women", "unknown"):
            v[f"{kind}_{s}_eligible"] = v[f"{kind}_{s}_took"] = v[f"{kind}_{s}_days"] = 0
    if book and book.start <= until:
        main = {t for t in book.types if book.rule(t)["how"] == "worked"} or {t for t in book.types if book.rule(t)["carry"]}
        for e in there:
            now, met = lv.walk(book, e, until)
            for kind, types in (("el", main), ("sl", {t for t in book.types if t not in main and book.rule(t)["paid"] and not book.rule(t)["women"]})):
                n = sum((m["paid"] if x.type_id in types else 0) + (m["also"] if x.also_id in types else 0) for x, m in met.items() if x.start.year == year)
                v[f"{kind}_{who[e.id]}_eligible"] += any(now[t]["given"] for t in types if now.get(t) and now[t]["given"] is not None)
                v[f"{kind}_{who[e.id]}_took"] += bool(n)
                v[f"{kind}_{who[e.id]}_days"] += float(n)
    first, want = max(date(year, 4, 1) if year == 2026 else a, a), []
    while first <= min(z, until):
        if any(e.joined <= g.ends(first)[1] and (e.left is None or e.left >= first) for e in there):
            want.append(first)
        first = g.add_months(first, 1)
    return {"values": v, "no_days": [f"{m:%Y-%m}" for m in want if m not in seen], "no_pay": [f"{m:%Y-%m}" for m in want if m not in wages],
            "early": year == 2026 and any(e.joined < date(2026, 4, 1) for e in there)}
