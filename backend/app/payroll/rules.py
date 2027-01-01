"""The rates payroll works with, each kept from its own start date so that a new rule never changes an old month.

All-India rules (PF, ESI) are here in code. Rules that differ by state (professional tax, labour welfare fund, minimum wages)
start from BUILTIN below; a firm admin adds or corrects them on the Rules page, which saves a row (PayRule) that takes the
place of the built-in rule with the same kind, state and start date. "confirmed" means somebody read the official text:
a rule not confirmed is still used, but every month that uses it says so.

Read on 31-Dec-2026: PF limit, Labour Ministry release and EPFO's questions and answers on S.O. 5109(E); ESI, esic.gov.in/contribution;
Karnataka professional tax, Karnataka Act 33 of 2025. The other states come from a published list, not from their notifications.
"""

from __future__ import annotations

from datetime import date
from typing import Any

KINDS = ("pt", "lwf", "minwage")
STATES = ("Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh",
          "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand",
          "Karnataka", "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha",
          "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal")

PF_LIMIT = ((date(2014, 9, 1), 15000), (date(2026, 9, 17), 25000))
PF = {"employee": "0.12", "employer": "0.12", "pension": "0.0833", "insurance": "0.005", "charges": "0.005", "charges_min": 500}
ESI = {"employee": "0.0075", "employer": "0.0325", "limit": 21000, "limit_disability": 25000, "free_daily": 176}
FIRST_MONTH = date(2026, 4, 1)  # nothing before the rates above were checked for
PENSION_AGE = 58


def _pt(state, frm, slabs, due=None, basis="month", months=None, women=None, confirmed=False, source=None, note=None):
    row = lambda x: {"from": x[0], "tax": x[1], "feb": x[2] if len(x) > 2 else None}  # noqa: E731
    return {"kind": "pt", "state": state, "from": frm, "confirmed": confirmed, "source": source, "note": note,
            "data": {"basis": basis, "slabs": [row(x) for x in slabs], "women": [row(x) for x in women] if women else None, "due_day": due, "months": months}}


LIST = "https://satinhr.com/blog/professional-tax-slab-state-wise/"
_ZONES = (("Zone 1, Bengaluru city", (19972.60, 18570.47, 17295.81, 16137.03)), ("Zone 2, other city corporations", (19238.15, 17902.79, 16688.83, 15585.23)),
          ("Zone 3, other district headquarters", (18538.68, 17266.91, 16110.75, 15059.70)), ("Zone 4, all other places", (17872.51, 16661.30, 15560.20, 14559.20)))
_SKILLS = ("highly skilled", "skilled", "semi-skilled", "unskilled")

BUILTIN: tuple[dict[str, Any], ...] = (
    _pt("Karnataka", date(2025, 4, 1), [(25000, 200, 300)], due=20, confirmed=True,
        source="https://taxguru.in/corporate-law/karnataka-tax-profession-trades-callings-employments-amendment-act2025.html", note="Karnataka Act 33 of 2025"),
    _pt("Maharashtra", date(2023, 7, 1), [(7501, 175), (10001, 200, 300)], women=[(25001, 200, 300)], due=15, source=LIST),
    _pt("Telangana", None, [(15001, 150), (20001, 200)], due=10, source=LIST),
    _pt("Andhra Pradesh", None, [(15001, 150), (20001, 200)], due=10, source=LIST),
    _pt("Gujarat", None, [(12001, 200)], due=15, source=LIST),
    _pt("West Bengal", date(2026, 10, 1), [(20001, 100), (30001, 140), (50001, 170), (100001, 208)], due=21, source=LIST),
    _pt("Assam", date(2025, 4, 1), [(15001, 180), (25000, 208)], source=LIST),
    _pt("Tamil Nadu", date(2024, 10, 1), [(21001, 180), (30001, 425), (45001, 930), (60001, 1025), (75001, 1250)], basis="half_year", months=[8, 1], due=15,
        source=LIST, note="Chennai's rates. Other places in Tamil Nadu can differ."),
    _pt("Madhya Pradesh", None, [(225001, 1500), (300001, 2000), (400001, 2500)], basis="year", due=10, source=LIST),
    _pt("Odisha", date(2026, 4, 1), [], source=LIST, note="The tax ended from 1-Apr-2026"),
    *(_pt(s, None, [], source=LIST, note="No professional tax") for s in
      ("Delhi", "Haryana", "Uttar Pradesh", "Rajasthan", "Uttarakhand", "Himachal Pradesh", "Goa", "Chandigarh", "Jammu and Kashmir", "Arunachal Pradesh")),
    {"kind": "lwf", "state": "Karnataka", "from": date(2025, 1, 1), "confirmed": False,
     "source": "https://taxbykk.com/news/karnataka/2026-12/labour-welfare-fund-2026-due-15-january-2027/", "note": "Once a year, for those on the rolls on 31 December",
     "data": {"employee": 50, "employer": 100, "months": [12], "min_employees": 10, "due_day": 15}},
    {"kind": "minwage", "state": "Karnataka", "from": date(2026, 4, 1), "confirmed": False, "source": "https://futurexsolutions.com/karnataka-minimum-wages-2026-27/",
     "note": "Shops and commercial establishments only", "data": {"rows": [{"name": f"Shops and offices, {z}, {s}", "amount": a} for z, amts in _ZONES for s, a in zip(_SKILLS, amts)]}},
)


def pf_limits(first: date, last: date) -> list[tuple[int, int]]:
    """(days, limit) for each stretch of the month with one PF limit."""
    marks = [(max(d, first), lim) for i, (d, lim) in enumerate(PF_LIMIT) if d <= last and (i + 1 == len(PF_LIMIT) or PF_LIMIT[i + 1][0] > first)]
    ends = [m[0] for m in marks[1:]]
    out = [((ends[i] if i < len(ends) else date.fromordinal(last.toordinal() + 1)) - m[0]).days for i, m in enumerate(marks)]
    return [(n, m[1]) for n, m in zip(out, marks)]


def merged(own: list[dict]) -> list[dict]:
    """The firm's rules in place of, or beside, the built-in ones."""
    key = lambda r: (r["kind"], r["state"], r["from"])  # noqa: E731
    mine = {key(r): r for r in own}
    rows = [mine.pop(key(b), {**b, "id": None}) for b in BUILTIN] + list(mine.values())
    return sorted(rows, key=lambda r: (KINDS.index(r["kind"]), r["state"] != "Karnataka", r["state"], -(r["from"] or date.min).toordinal()))


def pick(rules: list[dict], kind: str, state: str, on: date) -> dict | None:
    got = [r for r in rules if r["kind"] == kind and r["state"] == state and (r["from"] is None or r["from"] <= on)]
    return max(got, key=lambda r: r["from"] or date.min, default=None)
