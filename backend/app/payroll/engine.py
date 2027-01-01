"""One employee's pay for one month. No database here: everything comes in, a plain dict of whole rupees goes out.

Wages for PF and ESI follow the Code on Social Security, section 2(88): house rent, conveyance, overtime, incentive, bonus and
repaid expenses are left out, but only up to half of all the pay. What they are above half is added back.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from app.payroll import rules as R

D = Decimal
# kind of a part of the salary: (label, counts as wages)
PART_KINDS = {"basic": ("Basic", True), "da": ("Dearness allowance", True), "special": ("Special allowance", True), "other": ("Other allowance", True),
              "hra": ("House rent allowance", False), "conveyance": ("Conveyance", False), "incentive": ("Incentive", False), "expenses": ("Expenses paid back", False)}


def rupee(x: D) -> int:
    return int(D(x).quantize(D(1), ROUND_HALF_UP))


def up(x: D) -> int:
    return int(D(x).quantize(D(1), ROUND_CEILING))


def ends(month: date) -> tuple[date, date]:
    return month.replace(day=1), month.replace(day=calendar.monthrange(month.year, month.month)[1])


def add_months(m: date, n: int) -> date:
    y, k = divmod(m.year * 12 + m.month - 1 + n, 12)
    return date(y, k + 1, 1)


def esi_period(month: date) -> list[date]:
    """The months of the ESI contribution period: April to September, October to March."""
    start = date(month.year, 4, 1) if 4 <= month.month <= 9 else date(month.year - (month.month < 4), 10, 1)
    return [add_months(start, i) for i in range(6)]


def fin_year(month: date) -> list[date]:
    start = date(month.year - (month.month < 4), 4, 1)
    return [add_months(start, i) for i in range(12)]


def age_on(dob: date | None, on: date) -> int | None:
    return None if dob is None else on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def wages(parts: list[tuple[str, int]]) -> dict:
    """parts: (kind, amount), kind in PART_KINDS or overtime / bonus."""
    total = sum((a for _, a in parts), 0)
    out = sum((a for k, a in parts if not PART_KINDS.get(k, ("", False))[1]), 0)
    back = max(D(0), D(out) - D(total) / 2)
    return {"total": total, "left_out": out, "added_back": rupee(back), "wages": rupee(D(total) - out + back)}


def tax_slab(slabs: list[dict], income, feb=False) -> int:
    hit = None
    for s in sorted(slabs, key=lambda s: s["from"]):
        if income >= s["from"]:
            hit = s
    if not hit:
        return 0
    return int(hit["feb"]) if feb and hit.get("feb") is not None else int(hit["tax"])


def professional_tax(rule: dict, month: date, gross: int, woman: bool, incomes: dict[date, int]) -> int:
    """incomes: pay of each month of the financial year, paid or expected, for the states that go by half-year or year."""
    d = rule["data"]
    slabs = d["women"] if woman and d.get("women") else d["slabs"]
    basis = d.get("basis") or "month"
    if basis == "month":
        return tax_slab(slabs, gross, feb=month.month == 2)
    if basis == "half_year":
        if month.month not in (d.get("months") or [9, 3]):
            return 0
        half = esi_period(month)  # the same two halves of the year
        return tax_slab(slabs, sum(incomes.get(m, 0) for m in half))
    if not gross:
        return 0
    year = tax_slab(slabs, sum(incomes.values()))
    each = year // 12
    return year - 11 * each if month.month == 3 else each


def pf_wages(w: int, month: date, full: bool) -> tuple[int, int]:
    """(wages PF is worked out on, the part of it that pension and insurance are worked out on)."""
    first, last = ends(month)
    days = (last - first).days + 1
    capped = rupee(sum((D(min(w, lim)) * n / days for n, lim in R.pf_limits(first, last)), D(0)))
    return (w if full else capped), capped


def salary_of(salaries: list[dict], first: date, last: date) -> list[tuple[int, list[dict]]]:
    """(days, parts) for each stretch between first and last with one salary. salaries: {from, parts}, any order."""
    s = sorted((x for x in salaries if x["from"] <= last), key=lambda x: x["from"])
    s = [x for i, x in enumerate(s) if i + 1 == len(s) or s[i + 1]["from"] > first]
    out = []
    for i, x in enumerate(s):
        a = max(first, x["from"])
        b = s[i + 1]["from"] - timedelta(days=1) if i + 1 < len(s) else last
        out.append(((b - a).days + 1, x["parts"]))
    return out


def pay(e: dict, given: dict, month: date, *, company: dict, rules: list[dict], heads: dict[str, int], esi_before: bool = False, incomes: dict | None = None,
        last_full: int | None = None) -> dict:
    """e: the employee with salaries. given: off, overtime, bonus, arrears, loan, tds. company: the payroll settings.
    heads: employees on the rolls by state. esi_before: was in ESI earlier in this contribution period.
    Returns figures, and "points": [{"stop": bool, "text"}]. A point that stops keeps the month from being approved."""
    points: list[dict] = []
    stop = lambda t: points.append({"stop": True, "text": t})  # noqa: E731
    warn = lambda t: points.append({"stop": False, "text": t})  # noqa: E731
    first, last = ends(month)
    cal = (last - first).days + 1
    a, b = max(first, e["joined"]), min(last, e["left"] or last)
    active = (b - a).days + 1
    num = {k: D(str(given.get(k) or 0)) for k in ("off", "overtime", "bonus", "arrears", "loan", "tds")}
    off = num["off"]
    if off > active:
        stop(f"{off.normalize():f} unpaid days, but only {active} days on the rolls this month")
        off = D(active)
    stretches = salary_of(e["salaries"], a, b)
    if sum(n for n, _ in stretches) < active:
        stop("No salary entered" if not stretches else "No salary entered for the first days of the month")
    # what each part comes to: by calendar days on the rolls, less the unpaid days
    basis = D(cal) if company.get("day_basis", "calendar") == "calendar" else D(str(company["day_basis"]))
    keep = max(D(0), 1 - off * cal / (basis * active)) if active else D(0)
    if off == active:
        keep = D(0)
    earned: dict[tuple[str, str], D] = {}
    for n, parts in stretches:
        for p in parts:
            key = (p["kind"], p["name"])
            earned[key] = earned.get(key, D(0)) + D(str(p["amount"])) * n / cal * keep
    lines = [{"kind": k, "name": n, "amount": rupee(v)} for (k, n), v in earned.items()]
    if num["overtime"]:
        lines.append({"kind": "overtime", "name": "Overtime", "amount": rupee(num["overtime"])})
    if num["bonus"]:
        lines.append({"kind": "bonus", "name": "Bonus or incentive", "amount": rupee(num["bonus"])})
    if num["arrears"]:
        lines.append({"kind": "other", "name": "Arrears", "amount": rupee(num["arrears"])})
    w = wages([(x["kind"], x["amount"]) for x in lines])
    gross, wage = w["total"], w["wages"]
    full_parts = stretches[-1][1] if stretches else []
    fw = wages([(p["kind"], rupee(D(str(p["amount"])))) for p in full_parts])
    if w["added_back"]:
        warn(f"Allowances are over half of the pay, so ₹{w['added_back']:,} is added back for PF and ESI")

    # PF
    pf_on = bool(company.get("pf_on", True) and e.get("pf", True))
    full = e.get("pf_on_full") or False
    pfw, epsw = pf_wages(wage, month, full) if pf_on else (0, 0)
    pf = rupee(D(pfw) * D(R.PF["employee"]))
    pension = rupee(D(epsw) * D(R.PF["pension"])) if pf_on and e.get("pension", True) else 0
    age = age_on(e.get("dob"), last)
    if pf_on:
        if not e.get("uan"):
            warn("No UAN, so the PF file can't be made")
        if e.get("pension", True) and age is not None and age >= R.PENSION_AGE:
            warn(f"Is {R.PENSION_AGE} or over: pension usually stops. Untick Pension member if so")
        if any(lim != R.PF_LIMIT[-1][1] for _, lim in R.pf_limits(first, last)) and len(R.pf_limits(first, last)) > 1:
            warn("The PF limit changed on 17-Sep-2026. For someone who came into PF or pension on that day, work this month out by hand")

    # ESI: decided on the usual salary of a full month, and kept till the contribution period ends
    limit = R.ESI["limit_disability"] if e.get("disability") else R.ESI["limit"]
    choice = e.get("esi") or "auto"
    covered = bool(company.get("esi_on", True)) and choice != "no" and (choice == "yes" or esi_before or 0 < fw["wages"] <= limit)
    esi = esi_co = 0
    paid = max(D(0), D(active) - off)
    if covered and wage:
        esi_co = up(D(wage) * D(R.ESI["employer"]))
        esi = 0 if paid and D(wage) / paid <= R.ESI["free_daily"] else up(D(wage) * D(R.ESI["employee"]))
        if not e.get("esi_no"):
            warn("No ESI number, so the ESI file can't be made")
        if fw["wages"] > limit:
            warn(f"Wages are over ₹{limit:,}. Kept in ESI till the contribution period ends")

    # professional tax
    pt = 0
    rule = R.pick(rules, "pt", e["state"], last)
    if not company.get("pt_on", True):
        pass
    elif rule is None:
        stop(f"No professional tax rule for {e['state']}. Add it under Rules by state")
    elif e.get("pt_exempt"):
        pass
    else:
        inc = {**(incomes or {}), month.replace(day=1): gross}
        pt = professional_tax(rule, month, gross, e.get("gender") == "F", inc)
        if not rule["confirmed"]:
            warn(f"The professional tax rule of {e['state']} is not confirmed yet")
        if pt and age is not None and age >= 60:
            warn("Is 60 or over: check if exempt from professional tax")

    # labour welfare fund
    lwf = lwf_co = 0
    lr = R.pick(rules, "lwf", e["state"], last) if company.get("lwf_on", True) else None
    if lr and gross and month.month in lr["data"]["months"] and b == last and heads.get(e["state"], 0) >= (lr["data"].get("min_employees") or 0):
        lwf, lwf_co = int(lr["data"]["employee"]), int(lr["data"]["employer"])
        if not lr["confirmed"]:
            warn(f"The labour welfare fund rule of {e['state']} is not confirmed yet")

    if e.get("min_wage"):
        mr = R.pick(rules, "minwage", e["state"], last)
        row = next((x for x in (mr or {"data": {"rows": []}})["data"]["rows"] if x["name"] == e["min_wage"]), None)
        if row is None:
            warn("The minimum wage chosen for this employee is not in the rules now")
        elif stretches and fw["wages"] < D(str(row["amount"])):
            warn(f"Wages of ₹{fw['wages']:,} a month are below the minimum of ₹{row['amount']:,.2f}")

    loan, tds = rupee(num["loan"]), rupee(num["tds"])
    cuts = pf + esi + pt + lwf + tds + loan
    net = gross - cuts
    if net < 0:
        stop(f"The deductions are ₹{-net:,} more than the pay")
    elif wage and cuts > D(wage) / 2:
        warn("The deductions are over half of the wages, more than the wage law allows")
    if net > 0 and e.get("pay_by", "bank") == "bank" and not (e.get("account") and e.get("ifsc")):
        warn("No bank account, so left out of the bank file")
    if last_full and fw["total"] and abs(fw["total"] - last_full) * 4 > last_full:
        warn(f"Salary changed from ₹{last_full:,} to ₹{fw['total']:,} a month")
    return {"days": cal, "on_rolls": active, "off": float(off), "paid_days": float(paid), "earnings": lines, "gross": gross, "full": fw["total"],
            "left_out": w["left_out"], "added_back": w["added_back"], "wages": wage, "pf_wages": pfw, "pension_wages": epsw if pension else 0, "insurance_wages": epsw,
            "pf": pf, "pension": pension, "pf_co": pf - pension, "esi_covered": covered, "esi": esi, "esi_co": esi_co, "pt": pt, "lwf": lwf, "lwf_co": lwf_co,
            "tds": tds, "loan": loan, "deductions": cuts, "net": net, "state": e["state"], "points": points}


SUMS = ("gross", "wages", "pf", "esi", "pt", "lwf", "tds", "loan", "deductions", "net", "pension", "pf_co", "esi_co", "lwf_co", "pf_wages", "pension_wages", "insurance_wages")


def totals(rows: list[dict]) -> dict:
    t = {k: sum(r[k] for r in rows) for k in SUMS}
    members = any(r["pf_wages"] for r in rows)
    t["insurance"] = rupee(D(t["insurance_wages"]) * D(R.PF["insurance"]))
    t["charges"] = max(R.PF["charges_min"], rupee(D(t["pf_wages"]) * D(R.PF["charges"]))) if members else 0
    t["pf_all"] = t["pf"] * 2 + t["insurance"] + t["charges"]
    t["esi_all"] = t["esi"] + t["esi_co"]
    t["company"] = t["pf"] + t["insurance"] + t["charges"] + t["esi_co"] + t["lwf_co"]
    t["employees"] = len(rows)
    by: dict[str, dict] = {}
    for r in rows:
        s = by.setdefault(r["state"], {"pt": 0, "pt_n": 0, "lwf": 0, "lwf_n": 0})
        s["pt"] += r["pt"]
        s["pt_n"] += bool(r["pt"])
        s["lwf"] += r["lwf"] + r["lwf_co"]
        s["lwf_n"] += bool(r["lwf"] or r["lwf_co"])
    t["states"] = by
    return t
