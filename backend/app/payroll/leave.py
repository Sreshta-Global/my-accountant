"""Leave: what is given, what is taken, and what becomes loss of pay.

Each employee is walked month by month from the month the company started leave here. In a month: the days given at its start, then the leave in the order
it was taken, then what was earned by the days worked. Days over the balance are loss of pay, unless taken from another leave or waived."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction as F

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Client, PayEmployee, PayLeave, PayLeaveCredit, PayLeaveType, PayLine, PayMonth, PaySettings
from app.payroll import engine as g

RULE = {"how": "yearly", "days": 0, "per": 20, "part_year": True, "carry": False, "carry_max": None, "paid": True, "women": False, "after": 0, "all_days": False, "note": ""}
# how: yearly (all at the start of the year), monthly (a twelfth each month), worked (1 day for every `per` days worked), hand (only what is added), none (no number)
STANDARD = [
    ("Casual and sick leave", {"how": "yearly", "days": 12}),
    ("Earned leave", {"how": "worked", "per": 20, "carry": True, "carry_max": 45}),
    ("Maternity leave", {"how": "none", "women": True, "all_days": True, "note": "If ESI pays the maternity benefit, add it as Leave without pay, so that the company doesn't pay it again."}),
    ("Compensatory off", {"how": "hand"}),
    ("Leave without pay", {"how": "none", "paid": False}),
]
SETUP = {"from": None, "year_start": 1, "weekly_off": [6], "sat24": False, "holidays": []}


def setup(db: Session, client_id: int) -> dict:
    s = db.scalar(select(PaySettings).where(PaySettings.client_id == client_id))
    return {**SETUP, **(((s.data if s else None) or {}).get("leave") or {})}


def half(x: F) -> F:
    """Only whole and half days can be used."""
    return F(int(x * 2), 2) if x > 0 else F(0)


def num(x) -> float:
    return float(x)


@dataclass
class Book:
    """All that one company's leave is worked out from."""

    start: date  # the first month kept here
    year_start: int
    weekly: set[int]
    sat24: bool
    holidays: set[date]
    types: dict[int, PayLeaveType]
    leaves: dict[int, list] = field(default_factory=lambda: defaultdict(list))
    credits: dict[int, list] = field(default_factory=lambda: defaultdict(list))
    typed: dict[tuple[int, date], F] = field(default_factory=dict)  # unpaid days typed in Attendance
    who: dict[int, str] = field(default_factory=dict)

    def rule(self, tid: int) -> dict:
        return {**RULE, **self.types[tid].data}

    def works(self, d: date) -> bool:
        return not (d.weekday() in self.weekly or d in self.holidays or (self.sat24 and d.weekday() == 5 and (d.day - 1) // 7 in (1, 3)))

    def workdays(self, a: date, b: date) -> int:
        return sum(self.works(a + timedelta(days=i)) for i in range((b - a).days + 1))

    def count(self, tid: int, a: date, b: date) -> int:
        return (b - a).days + 1 if self.rule(tid)["all_days"] else self.workdays(a, b)

    def year_of(self, month: date) -> date:
        return date(month.year - (month.month < self.year_start), self.year_start, 1)


def book(db: Session, c: Client) -> Book | None:
    s = setup(db, c.id)
    if not s["from"]:
        return None
    b = Book(date.fromisoformat(s["from"]), s["year_start"], set(s["weekly_off"]), s["sat24"], {date.fromisoformat(h["on"]) for h in s["holidays"]},
             {t.id: t for t in db.scalars(select(PayLeaveType).where(PayLeaveType.client_id == c.id).order_by(PayLeaveType.id))})
    for x in db.scalars(select(PayLeave).where(PayLeave.client_id == c.id).order_by(PayLeave.start, PayLeave.id)):
        b.leaves[x.employee_id].append(x)
    for x in db.scalars(select(PayLeaveCredit).where(PayLeaveCredit.client_id == c.id).order_by(PayLeaveCredit.day, PayLeaveCredit.id)):
        b.credits[x.employee_id].append(x)
    if any(b.rule(t)["how"] == "worked" for t in b.types):
        for eid, when, given in db.execute(select(PayLine.employee_id, PayMonth.month, PayLine.given).join(PayMonth, PayMonth.id == PayLine.month_id).where(PayMonth.client_id == c.id, PayMonth.month >= b.start)):
            if (given or {}).get("off"):
                b.typed[(eid, when)] = F(str(given["off"]))
    return b


def walk(b: Book, e: PayEmployee, until: date, leaves: list | None = None, trail: list | None = None) -> tuple[dict[int, dict], dict]:
    """(what each type stands at when `until` ends, {leave: how its days were met}). trail gets each month: what it opened with, and the days worked."""
    kept = {t: b.rule(t) for t in b.types}
    bal = {t: F(0) for t, r in kept.items() if r["how"] != "none"}
    given, taken = {t: F(0) for t in bal}, {t: F(0) for t in kept}
    met: dict = {}
    begin = max(b.start, e.joined.replace(day=1))
    opening = {x.type_id: F(x.days) for x in b.credits.get(e.id, []) if x.opening} if begin == b.start else {}
    by_month = defaultdict(list)
    for x in sorted(b.leaves.get(e.id, []) if leaves is None else leaves, key=lambda x: (x.start, x.id or 10**9)):
        by_month[x.start.replace(day=1)].append(x)
    usable = {t: g.add_months(e.joined.replace(day=1), r["after"]) for t, r in kept.items()}

    def give(t: int, n: F) -> None:
        bal[t] += n
        given[t] += n

    k = begin
    while k <= until:
        first, last = g.ends(k)
        new_year = k.month == b.year_start
        for t in bal:
            r = kept[t]
            if new_year and k > begin:
                carried = (min(bal[t], F(r["carry_max"])) if r["carry_max"] is not None else bal[t]) if r["carry"] else min(bal[t], F(0))
                bal[t] = given[t] = carried
            if k == begin and t in opening:
                give(t, opening[t])
            elif r["how"] == "yearly" and (new_year or k == begin):
                left = 12 - (k.month - b.year_start) % 12
                give(t, half(F(str(r["days"])) * left / 12) if r["part_year"] else F(str(r["days"])))
            if r["how"] == "monthly" and not (k == begin and t in opening):
                give(t, F(str(r["days"])) / 12)
        if new_year and k > begin:
            for t in taken:
                taken[t] = F(0)
        for x in b.credits.get(e.id, []):
            if not x.opening and first <= x.day <= last and x.type_id in bal:
                give(x.type_id, F(x.days))
        opened, away, worked = dict(bal), F(0), F(0)
        for x in by_month.get(k, []):
            days, before = F(x.days), {t: half(bal[t]) if (x.start >= _from(e.joined, usable[t], kept[t]["after"])) else F(0) for t in bal}
            away += min(days, b.workdays(x.start, x.end))
            if x.lop is not None:
                paid, also, lop = F(x.paid), F(x.paid_also), F(x.lop)
                over = days - paid - also
            else:
                paid = days if x.type_id not in bal else min(days, before[x.type_id])
                if not kept[x.type_id]["paid"]:
                    paid = F(0)
                also = F(0)
                if x.also_id and x.also_id != x.type_id and kept[x.also_id]["paid"]:
                    also = min(days - paid, before.get(x.also_id, days))
                over = days - paid - also
                lop = over - min(over, F(x.waived))
            for t, n in ((x.type_id, paid), (x.also_id, also)):
                if n and t in bal:
                    bal[t] -= n
                if n and t:
                    taken[t] += n
            met[x] = {"before": before, "paid": paid, "also": also, "over": over, "waived": over - lop, "lop": lop}
        a, z = max(first, e.joined), min(last, e.left or last)
        if a <= z:
            worked = max(F(0), b.workdays(a, z) - away - b.typed.get((e.id, k), F(0)))
            for t in bal:
                if kept[t]["how"] == "worked":
                    give(t, worked / kept[t]["per"])
        if trail is not None:
            trail.append({"month": k, "opened": opened, "worked": worked})
        k = g.add_months(k, 1)
    return {t: {"given": given.get(t), "taken": taken[t], "left": bal.get(t)} for t in kept}, met


def _from(joined: date, month: date, after: int) -> date:
    """The day a leave can first be used: the same day of a later month, or its last day."""
    return min(g.ends(month)[1], month + timedelta(days=joined.day - 1)) if after else joined


def of_month(db: Session, c: Client, month: date, people: list[PayEmployee]) -> dict[int, dict]:
    """For the salary: loss of pay and what is left, by employee. Empty when the company doesn't keep leave here."""
    b = book(db, c)
    if b is None or month < b.start:
        return {}
    out = {}
    for e in people:
        now, met = walk(b, e, month)
        here = [(x, m) for x, m in met.items() if x.start.replace(day=1) == month]
        waived = [(x, m) for x, m in here if m["waived"]]
        out[e.id] = {"days": num(sum(F(x.days) for x, _ in here)), "paid": num(sum(m["paid"] + m["also"] for _, m in here)), "lop": num(sum(m["lop"] for _, m in here)), "waived": num(sum(m["waived"] for _, m in here)),
                     "why": [f"{num(m['waived']):g} {'day' if m['waived'] <= 1 else 'days'}, by {x.waived_by}: {x.reason}" for x, m in waived],
                     "left": [[b.types[t].name, num(half(v["left"]))] for t, v in now.items() if v["left"] is not None and not b.types[t].off and (v["given"] or v["taken"])]}
    return out


def freeze(db: Session, c: Client, month: date, people: list[PayEmployee]) -> None:
    """The month is approved: how each leave was met stays as it is now."""
    b = book(db, c)
    for e in people if b else []:
        for x, m in walk(b, e, month)[1].items():
            if x.start.replace(day=1) == month:
                x.paid, x.paid_also, x.lop = (Decimal(str(num(m[k]))) for k in ("paid", "also", "lop"))


def loosen(db: Session, c: Client, month: date) -> None:
    for x in db.scalars(select(PayLeave).where(PayLeave.client_id == c.id, PayLeave.start >= month, PayLeave.start <= g.ends(month)[1])):
        x.paid = x.paid_also = x.lop = None
