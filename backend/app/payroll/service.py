"""Payroll over the database: people, months, approving, and what is still to be done."""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt, encrypt
from app.models import Client, PayEmployee, PayLine, PayMonth, PayRule, PaySettings
from app.payroll import engine as g
from app.payroll import leave
from app.payroll import rules as R

SECRET = ("pan", "uan", "esi_no", "account", "ifsc")
GIVEN = ("off", "overtime", "bonus", "arrears", "loan", "tds")
SHAPES = {"pan": (r"[A-Z]{5}\d{4}[A-Z]", "PAN is 5 letters, 4 digits and a letter"), "uan": (r"\d{12}", "UAN is 12 digits"), "esi_no": (r"\d{10}", "ESI number is 10 digits"),
          "account": (r"[A-Z0-9]{6,20}", "Bank account number is 6 to 20 digits"), "ifsc": (r"[A-Z]{4}0[A-Z0-9]{6}", "IFSC is 4 letters, a zero and 6 more characters")}
DEFAULTS = {"name": "", "address": "", "state": "Karnataka", "pf_code": "", "esi_code": "", "pt_no": "", "pf_on": True, "esi_on": True, "pt_on": True, "lwf_on": True,
            "day_basis": "calendar", "org_id": None, "ledgers": {}}


def month_of(text: str) -> date:
    m = re.fullmatch(r"(\d{4})-(\d{2})", text or "")
    if not m or not 1 <= int(m[2]) <= 12:
        raise HTTPException(400, "Choose a month")
    d = date(int(m[1]), int(m[2]), 1)
    if d < R.FIRST_MONTH:
        raise HTTPException(400, f"Payroll starts from {R.FIRST_MONTH:%B %Y}. The rates of earlier months are not kept here.")
    if d > g.add_months(date.today(), 1):
        raise HTTPException(400, "That month is too far ahead")
    return d


def settings(db: Session, c: Client) -> dict:
    s = db.scalar(select(PaySettings).where(PaySettings.client_id == c.id))
    out = {**DEFAULTS, **((s.data if s else None) or {})}
    out.pop("letters", None)  # the wording of the letters, see app.payroll.letters
    out.pop("leave", None)  # see app.payroll.leave
    out.pop("registers", None)  # see app.payroll.registers
    out["name"] = out["name"] or c.name
    out["org_id"] = out["org_id"] if out["org_id"] in {o.id for o in c.orgs} else (c.orgs[0].id if c.orgs else None)
    return out


def firm_rules(db: Session, firm_id: int) -> list[dict]:
    own = [{"id": r.id, "kind": r.kind, "state": r.state, "from": r.starts, "data": r.data, "confirmed": r.confirmed, "source": r.source, "note": r.note}
           for r in db.scalars(select(PayRule).where(PayRule.firm_id == firm_id).order_by(PayRule.id))]
    return R.merged(own)


def secrets(e: PayEmployee) -> dict:
    return json.loads(decrypt(e.secret)) if e.secret else {}


def person(e: PayEmployee, open_secrets: bool = True) -> dict:
    d = dict(e.data or {})
    return {**d, **(secrets(e) if open_secrets else {}), "id": e.id, "code": e.code, "name": e.name, "state": e.state, "joined": e.joined, "left": e.left,
            "dob": date.fromisoformat(d["dob"]) if d.get("dob") else None,
            "salaries": [{"id": s.id, "from": s.starts, "parts": s.parts} for s in e.salaries]}


def shape_problems(v: dict) -> list[str]:
    return [say for k, (rx, say) in SHAPES.items() if v.get(k) and not re.fullmatch(rx, v[k])]


def on_rolls(db: Session, client_id: int, month: date) -> list[PayEmployee]:
    first, last = g.ends(month)
    return list(db.scalars(select(PayEmployee).where(PayEmployee.client_id == client_id, PayEmployee.joined <= last,
                                                     (PayEmployee.left.is_(None)) | (PayEmployee.left >= first)).order_by(PayEmployee.code)))


def month_row(db: Session, c: Client, month: date, make: bool = False, lock: bool = False) -> PayMonth | None:
    q = select(PayMonth).where(PayMonth.client_id == c.id, PayMonth.month == month)
    m = db.scalar(q.with_for_update() if lock else q)
    if m is None and make:
        from sqlalchemy.exc import IntegrityError

        try:
            with db.begin_nested():
                db.add(PayMonth(firm_id=c.firm_id, client_id=c.id, month=month, done={}))
                db.flush()
        except IntegrityError:  # someone else opened it at the same moment
            pass
        m = db.scalar(q.with_for_update() if lock else q)
    return m


def given_of(db: Session, m: PayMonth | None) -> dict[int, dict]:
    return {x.employee_id: x.given or {} for x in db.scalars(select(PayLine).where(PayLine.month_id == m.id))} if m else {}


def work_out(db: Session, c: Client, month: date, m: PayMonth | None, company: dict | None = None, rules: list[dict] | None = None) -> list[dict]:
    """Every employee's pay as it stands now. An approved month is read as it was approved, never worked out again."""
    if m and m.status == "approved":
        rows = []
        for x in db.scalars(select(PayLine).where(PayLine.month_id == m.id, PayLine.result.is_not(None))):
            p = json.loads(decrypt(x.person)) if x.person else {}
            rows.append({"employee_id": x.employee_id, "person": p, "given": x.given or {}, **x.result})
        return sorted(rows, key=lambda r: str(r["person"].get("code")))
    company = company or settings(db, c)
    rules = rules or firm_rules(db, c.firm_id)
    people = on_rolls(db, c.id, month)
    _, last = g.ends(month)
    heads: dict[str, int] = {}
    for e in people:
        if e.left is None or e.left >= last:
            heads[e.state] = heads.get(e.state, 0) + 1
    given = given_of(db, m)
    away = leave.of_month(db, c, month, people)
    year = g.fin_year(month)
    past: dict[int, dict[date, dict]] = {}
    span = {*year, *g.esi_period(month), g.add_months(month, -1)}
    for when, x in db.execute(select(PayMonth.month, PayLine).join(PayLine, PayLine.month_id == PayMonth.id)
                              .where(PayMonth.client_id == c.id, PayMonth.status == "approved", PayMonth.month.in_(span))):
        if x.result:
            past.setdefault(x.employee_id, {})[when] = x.result
    out = []
    for e in people:
        p = person(e)
        was = p.pop("title_was", None)  # a promotion from a later month: till then the payslip shows the old post
        if was and last.isoformat() < was["until"]:
            p["designation"] = was["title"]
        mine = past.get(e.id, {})
        incomes = {}
        for k in year:
            a, b = g.ends(k)
            if k in mine:
                incomes[k] = mine[k]["gross"]
            elif e.joined <= b and (e.left is None or e.left >= a):
                got = g.salary_of(p["salaries"], a, b)
                incomes[k] = sum(g.rupee(Decimal(str(x["amount"]))) for x in got[-1][1]) if got else 0
        before = any(mine[k]["esi_covered"] for k in g.esi_period(month) if k < month and k in mine)
        typed, out_ = given.get(e.id, {}), away.get(e.id)
        r = g.pay(p, {**typed, "off": float(typed.get("off") or 0) + out_["lop"]} if out_ else typed, month, company=company, rules=rules, heads=heads, esi_before=before, incomes=incomes,
                  last_full=(mine.get(g.add_months(month, -1)) or {}).get("full"))
        if out_:
            r["leave"] = out_
            r["points"] += [{"stop": False, "text": f"Loss of pay waived for {w}"} for w in out_["why"]]
            if out_["lop"] and typed.get("off"):
                r["points"].append({"stop": False, "text": f"{typed['off']:g} unpaid days are typed in Attendance, besides the loss of pay from Leave ({out_['lop']:g}). Check that no day is cut twice"})
        shown = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in p.items() if k != "salaries"}
        out.append({"employee_id": e.id, "person": shown, "given": given.get(e.id, {}), **r})
    return out


def points(rows: list[dict]) -> list[dict]:
    """The same remark on several people is said once, with their names."""
    seen: dict[tuple[bool, str], list[str]] = {}
    for r in rows:
        for p in r["points"]:
            seen.setdefault((p["stop"], p["text"]), []).append(r["person"]["name"])
    return [{"stop": k[0], "text": k[1], "who": v} for k, v in sorted(seen.items(), key=lambda x: not x[0][0])]


def approve(db: Session, c: Client, m: PayMonth, user_id: int, seen_net: int, now) -> dict:
    company = settings(db, c)
    rows = work_out(db, c, m.month, m, company)
    t = g.totals(rows)
    if not rows:
        raise HTTPException(409, "There is no employee this month")
    if any(p["stop"] for p in points(rows)):
        raise HTTPException(409, "First put right the points marked Must fix")
    if t["net"] != seen_net:
        raise HTTPException(409, f"The figures have changed since you opened this page: the pay is now ₹{t['net']:,}. Check again, then approve.")
    lines = {x.employee_id: x for x in db.scalars(select(PayLine).where(PayLine.month_id == m.id))}
    for r in rows:
        x = lines.pop(r["employee_id"], None)
        if x is None:
            x = PayLine(firm_id=c.firm_id, client_id=c.id, month_id=m.id, employee_id=r["employee_id"], given={})
            db.add(x)
        x.result = {k: v for k, v in r.items() if k not in ("employee_id", "person", "given")}
        x.person = encrypt(json.dumps(r["person"]))
    for x in lines.values():  # typed for someone who is not on the rolls any more
        db.delete(x)
    leave.freeze(db, c, m.month, on_rolls(db, c.id, m.month))
    m.status, m.totals, m.company, m.approved_by, m.approved_at, m.done = "approved", t, company, user_id, now, {}
    db.flush()
    return t


def dues(m: PayMonth, rules: list[dict]) -> list[dict]:
    """What an approved month still asks for: payments and uploads, with their dates."""
    t = m.totals or {}
    nxt = g.add_months(m.month, 1)
    day = lambda n: nxt.replace(day=n).isoformat() if n else None  # noqa: E731
    march = m.month.month == 3
    _, last = g.ends(m.month)
    people = lambda n: f"{n} employee{'' if n == 1 else 's'}"  # noqa: E731
    rows = [("bank", "Salary payment", t.get("net"), day(7), people(t.get('employees', 0))),
            ("pf", "PF file (ECR)", t.get("pf_all"), day(15), "Employee and company share, insurance and charges"),
            ("esi", "ESI file", t.get("esi_all"), day(15), "Employee and company share")]
    for s, v in sorted((t.get("states") or {}).items()):
        if v["pt"]:
            r = R.pick(rules, "pt", s, last)
            rows.append((f"pt:{s}", f"Professional tax, {s}", v["pt"], day((r or {"data": {}})["data"].get("due_day")), people(v['pt_n'])))
        if v["lwf"]:
            r = R.pick(rules, "lwf", s, last)
            rows.append((f"lwf:{s}", f"Labour welfare fund, {s}", v["lwf"], day((r or {"data": {}})["data"].get("due_day")), people(v["lwf_n"]) + ", with the company's share"))
    rows.append(("tds", "TDS on salary", t.get("tds"), nxt.replace(day=30).isoformat() if march else day(7), "Pay the challan. The quarterly return is not made here yet"))
    done = m.done or {}
    return [{"key": k, "label": label, "amount": a, "due": d, "about": about, "done": done.get(k)} for k, label, a, d, about in rows if a]


def headcount(db: Session, ids: list[int] | None) -> dict[int, int]:
    q = select(PayEmployee.client_id, func.count()).where((PayEmployee.left.is_(None)) | (PayEmployee.left >= date.today())).group_by(PayEmployee.client_id)
    return dict(db.execute(q if ids is None else q.where(PayEmployee.client_id.in_(ids))).all())
