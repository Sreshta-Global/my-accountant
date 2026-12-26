"""TDS check (Audit > Income Tax): is TDS deducted in the books as the Income-tax Act asks? Only deviations are listed.

Sums credited or paid to a person are added up per section and financial year (one person = one PAN, across vendor accounts). The
entry that crosses a limit makes the earlier ones liable too, as the Act does. TDS found on the entry is set against what was due;
TDS deducted elsewhere for the same person (a later bill, a separate journal) is then set against what is still short, oldest first.
The entries come from app.audit.tds_books, limits and rates from app.audit.tds_rules, the ledger mapping from app.audit.tds_setup.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import tds_rules as tr
from app.audit import tds_setup as ts
from app.audit.gst import books_url, fy_of, save_findings
from app.models import AuditRun, Firm, LedgerAccount, Org
from app.tally.books import gst_head

AREA = "income_tax"
TOL = 5.0  # rupees: TDS is often rounded
GST_RATES = (5, 12, 18, 28, 40)
DISALLOW = 0.30  # 40(a)(ia) / 35(b)(i): the share of the expense disallowed

MONEY = {"bank", "cash", "credit card", "payment clearing", "bank accounts", "cash-in-hand", "bank od a/c", "bank occ a/c"}
PARTY = {"accounts payable", "accounts receivable", "sundry creditors", "sundry debtors"}
CAPITAL = {"equity", "capital account", "reserves & surplus"}
LOAN = {"long term liability", "loans (liability)", "secured loans", "unsecured loans"}
LIABILITY = {"other current liability", "other liability", "current liabilities", "provisions"}
ASSET = {"fixed asset", "fixed assets"}
DIRECT = ("194J", "194C", "194I", "194H")  # sections for which a payment without a bill or the party's ledger is flagged
KIND_LABEL = {"bill": "Bill", "purchase": "Purchase", "expense": "Expense", "journal": "Journal", "payment": "Payment", "vendor_payment": "Vendor payment",
              "vendor_credit": "Vendor credit", "debit note": "Debit note"}

_SEC = [("section", "Section", "text")]
_WHO = [("party", "Party", "text"), ("pan", "PAN", "text")]
_NO = [("doc_no", "Entry no.", "text"), ("doc_date", "Date", "date")]
_DOC = _NO + [("doc_type", "Type", "text"), ("account", "Ledger", "text")]
# what is wrong comes before the working, so it shows without scrolling
_TDS = [("amount", "Amount (before GST)", "money"), ("rate", "Rate %", "text"), ("due", "TDS due", "money"), ("deducted", "TDS deducted", "money"),
        ("shortfall", "Shortfall", "money"), ("problem", "What is wrong", "text"), ("disallow", "Expense at risk (30%)", "money"),
        ("year_total", "Total to date", "money"), ("limit", "Limit", "money"), ("account", "Ledger", "text"), ("doc_type", "Type", "text")]
CHECKS = [
    ("not_deducted", "TDS not deducted", "The limit for the section was crossed and no TDS was found for this sum. Earlier entries of the year count "
     "once a yearly limit is crossed.", _WHO + _SEC + _NO + _TDS),
    ("short", "TDS deducted short", "TDS was deducted, but for less than the section's rate, or below 20% where no PAN is recorded for the party.",
     _WHO + _SEC + _NO + _TDS),
    ("section", "Wrong section", "The TDS was booked under a section other than the one the ledger is mapped to.",
     _WHO + _SEC + [("used", "Deducted under", "text")] + _NO + _TDS),
    ("on_gst", "TDS on the GST amount", "TDS was worked out on the bill including GST. It is due on the amount before GST where GST is shown separately.",
     _WHO + _SEC + _DOC + [("amount", "Amount (before GST)", "money"), ("rate", "Rate %", "text"), ("due", "TDS due", "money"),
                           ("deducted", "TDS deducted", "money"), ("excess", "Deducted in excess", "money")]),
    ("excess", "TDS deducted in excess", "More TDS was deducted than the section's rate asks, after setting it against anything short for the same party.",
     _WHO + _SEC + _DOC + [("amount", "Amount (before GST)", "money"), ("rate", "Rate %", "text"), ("due", "TDS due", "money"),
                           ("deducted", "TDS deducted", "money"), ("excess", "Deducted in excess", "money"), ("problem", "What is wrong", "text")]),
    ("direct", "Paid without a bill or party ledger", "A payment booked straight to a professional, contract, rent or commission ledger. Without the "
     "party's ledger, the yearly limit can't be followed.",
     _SEC + _DOC + [("party", "Party", "text"), ("text", "Narration", "text"), ("amount", "Amount", "money"), ("problem", "What is wrong", "text")]),
    ("provision", "Provision without TDS", "Fees or rent credited to an outstanding expenses or provision ledger without TDS. TDS is due on credit, whatever "
     "the ledger is called.", _SEC + _DOC + [("against", "Credited to", "text"), ("text", "Narration", "text"), ("amount", "Amount", "money"),
                                             ("rate", "Rate %", "text"), ("disallow", "Expense at risk (30%)", "money")]),
    ("salary", "Salary: check TDS", "A warning only: the books don't show an employee's tax regime, other income or declarations.",
     [("party", "Employee", "text"), ("account", "Ledger", "text"), ("amount", "Salary in the year", "money"), ("limit", "Limit", "money"),
      ("deducted", "TDS deducted", "money"), ("problem", "What to check", "text")]),
    ("pan", "PAN missing or wrong", "Parties on whom TDS is due with no usable PAN on record, or a PAN that differs from the one in their GSTIN.",
     [("party", "Party", "text"), ("pan", "PAN", "text"), ("gstin", "GSTIN", "text"), ("section", "Section", "text"),
      ("amount", "Paid or credited in the year", "money"), ("problem", "What is wrong", "text")]),
    ("foreign", "Foreign parties, not checked", "Sums to non-residents fall under section 195 (393(2) from 1 April 2026), which this check doesn't cover yet.",
     [("party", "Party", "text"), ("account", "Ledger", "text"), ("amount", "Paid or credited in the year", "money"), ("deducted", "TDS deducted", "money")]),
]
CODES = [c[0] for c in CHECKS]


def r2(v: float) -> float:
    return round(v + 0.0, 2)


def _f(check: str, key: str, data: dict, amount: float = 0.0, tax: float = 0.0, v: dict | None = None, level: str | None = None) -> dict:
    return {"check": check, "key": key, "level": level, "doc_kind": ((v or {}).get("kind") or "party")[:12], "zoho_id": ((v or {}).get("id") or "")[:120] or None,
            "doc_no": data.get("doc_no"), "doc_date": data.get("doc_date"), "party": data.get("party"), "amount": r2(amount), "tax": r2(tax), "data": data}


def _rule_for(rules: list[dict], party: str, section: str, day: str) -> dict | None:
    for r in rules:
        if (r.get("party") or "").strip().lower() == party.strip().lower() and (not r.get("section") or r["section"] == section) \
                and (not r.get("from") or r["from"] <= day) and (not r.get("to") or day <= r["to"]):
            return r
    return None


class Check:
    def __init__(self, vouchers, sections: dict[str, str], is_tds, tds_family, parties: dict[str, dict], rules: list[dict], payer: dict, rates: list[dict],
                 to: date):
        self.vs = sorted(vouchers, key=lambda v: (v["date"], v["number"]))
        self.sections, self.is_tds, self.tds_family = sections, is_tds, tds_family
        self.parties, self.rules, self.payer, self.rates, self.to = parties, rules, payer, rates, to.isoformat()
        self.events: dict[tuple, list[dict]] = defaultdict(list)  # (person, section) -> entries
        self.pool: dict[str, list[dict]] = defaultdict(list)  # person -> TDS with no expense on the entry
        self.found: list[dict] = []
        self.notes: list[str] = []
        self.salary: dict[str, dict] = {}
        self.overseas: dict[str, dict] = {}
        self.summary: dict[str, dict] = {}
        self.loose: list[str] = []  # TDS on entries whose expense ledger has no section

    # ---- who -----------------------------------------------------------------------------------------------------
    def info(self, name: str) -> dict:
        return self.parties.get(name.strip().lower()) or {"name": name, "pan": "", "gstin": "", "overseas": False}

    def pan(self, name: str) -> str:
        p = self.info(name)
        if tr.pan_ok(p["pan"]):
            return p["pan"]
        g = p["gstin"][2:12] if len(p["gstin"]) == 15 else ""
        return g if tr.pan_ok(g) else ""

    def person(self, name: str) -> str:
        return self.pan(name) or name.strip().lower()

    # ---- entries -> events ---------------------------------------------------------------------------------------
    def payees(self, v: dict, side: int) -> dict[str, float]:
        """Whom the entry credits (side -1) or debits (side 1), with the amounts: suppliers first, else a partner's capital or a lender's loan."""
        for groups in (PARTY, CAPITAL | LOAN):
            got: dict[str, float] = defaultdict(float)
            for ln in v["lines"]:
                if ln["group"] in groups and ln["amount"] * side > 0:
                    name = (ln["party"] or v["party"] or ln["ledger"]) if groups is PARTY and "accounts" in ln["group"] else ln["ledger"]
                    got[name] += abs(ln["amount"])
            if got:
                return dict(got)
        return {}

    def tds_on(self, v: dict) -> tuple[float, set[str]]:
        """TDS deducted on the entry (credits to TDS ledgers less debits, leaving out payments to the government) and its sections."""
        rows = [ln for ln in v["lines"] if self.is_tds(ln["ledger"], ln["group"])]
        net = -sum(ln["amount"] for ln in rows)
        if net < 0 and any(ln["group"] in MONEY for ln in v["lines"]):
            return 0.0, set()
        fams = {f for ln in rows if ln["amount"] < 0 for f in [self.tds_family(ln["ledger"])] if f and f != "any"}
        return r2(net), set(v["sections"]) or fams

    def split(self) -> None:
        for v in self.vs:
            tds, fams = self.tds_on(v)
            by_sec: dict[str, dict] = {}
            other_spend = False
            for ln in v["lines"]:
                sec = self.sections.get(ln["ledger"])
                if sec:
                    e = by_sec.setdefault(sec, {"base": 0.0, "ledgers": [], "asset": True})
                    e["base"] += ln["amount"]
                    e["ledgers"].append(ln["ledger"])
                    e["asset"] = e["asset"] and ln["group"] in ASSET
                elif ln["group"] in ts.SPEND:
                    other_spend = True
            by_sec = {s: e for s, e in by_sec.items() if abs(e["base"]) >= 0.01}
            if not by_sec:
                if tds:
                    who = self.payees(v, 1) or self.payees(v, -1)
                    if other_spend:
                        self.loose.append(f"{v['number'] or v['date']} ({', '.join(dict.fromkeys(ln['ledger'] for ln in v['lines'] if ln['group'] in ts.SPEND))})")
                    elif who:
                        total = sum(who.values())
                        for name, a in who.items():
                            self.pool[self.person(name)].append({"date": v["date"], "left": tds * a / total, "fams": fams})
                continue
            gst = sum(ln["amount"] for ln in v["lines"] if gst_head(ln["ledger"], ln["group"]) or re.search(r"\bgst\b", ln["ledger"].lower()))
            weight = {s: abs(e["base"]) * ((tr.rate_on(self.rates, s, v["date"]) or {}).get("other") or 0.01) for s, e in by_sec.items()}
            named = [s for s in by_sec if tr.family(s) in fams]
            if named:  # TDS booked under one of the entry's own sections belongs to it
                weight = {s: w if s in named else 0.0 for s, w in weight.items()}
            tw, tb = sum(weight.values()) or 1.0, sum(abs(e["base"]) for e in by_sec.values())
            for sec, e in by_sec.items():
                self.place(v, sec, e, tds * weight[sec] / tw, gst * abs(e["base"]) / tb, fams)

    def place(self, v: dict, sec: str, e: dict, tds: float, gst: float, fams: set[str]) -> None:
        paid = any(ln["group"] in MONEY and ln["amount"] < 0 for ln in v["lines"])
        who = self.payees(v, -1 if e["base"] > 0 else 1)
        direct = paid and not who
        if not who and sec == "194A":  # an instalment: interest and the lender's loan debited, the bank credited
            who = self.payees(v, 1)
            direct = False
            if not who and paid:
                return  # interest the company's own bank charged
        if not who and v["party"] and (v["kind"] in ("bill", "expense", "vendor_credit")):
            who = {v["party"]: 1.0}
        ledgers = ", ".join(dict.fromkeys(e["ledgers"]))
        doc = {"doc_no": v["number"], "doc_date": v["date"], "doc_type": KIND_LABEL.get(v["kind"], v.get("type") or v["kind"].replace("_", " ").title()),
               "account": ledgers}
        if sec == "192":
            for name, share in (who or {"": 1.0}).items():
                s = self.salary.setdefault(name, {"amount": 0.0, "tds": 0.0, "ledgers": set()})
                part = share / sum((who or {"": 1.0}).values())
                s["amount"] += e["base"] * part
                s["tds"] += tds * part
                s["ledgers"].add(ledgers)
            return
        label = tr.label(sec, v["date"])
        if tr.family(sec) in DIRECT and e["base"] > 0:
            row = tr.rate_on(self.rates, sec, v["date"])
            if direct:
                alone = row and e["base"] > (row["single"] or row["limit"])
                why = ("Paid as an expense, not through a bill" if who else "No party named: paid straight from bank or cash, with no bill or party ledger")
                self.found.append(_f("direct", f"{v['id']}:{sec}", {**doc, "section": label, "party": next(iter(who), ""), "text": v["text"], "amount": r2(e["base"]),
                                     "problem": why + ("; this payment alone is over the limit" + ("" if tds > 0 else " and no TDS was deducted") if alone else "")},
                                     e["base"], 0, v, "high" if alone and tds <= 0 else "warning"))
            elif not who and not paid and tds <= 0:
                cr = [ln for ln in v["lines"] if ln["amount"] < 0 and ln["group"] in LIABILITY and not gst_head(ln["ledger"], ln["group"])]
                if cr and row:
                    self.found.append(_f("provision", f"{v['id']}:{sec}", {**doc, "section": label, "party": "", "against": ", ".join(dict.fromkeys(ln["ledger"] for ln in cr)),
                                         "text": v["text"], "amount": r2(e["base"]), "rate": _pct(row["ind"], row["other"]), "disallow": r2(e["base"] * DISALLOW)},
                                         e["base"], 0, v))
        if not who:
            return
        total = sum(who.values()) or 1.0
        for name, share in who.items():
            part = share / total
            if self.info(name)["overseas"]:
                o = self.overseas.setdefault(name, {"amount": 0.0, "tds": 0.0, "ledgers": set()})
                o["amount"] += e["base"] * part
                o["tds"] += tds * part
                o["ledgers"].add(ledgers)
                continue
            self.events[(self.person(name), sec)].append({"v": v, "doc": doc, "party": name, "base": e["base"] * part, "tds": tds * part, "gst": gst * part,
                                                          "fams": fams, "asset": e["asset"], "several": len(who) > 1})

    # ---- one person, one section, one year -----------------------------------------------------------------------
    def skip(self, sec: str) -> bool:
        if sec == "194T":
            return self.payer["kind"] != "firm"
        if sec == "194Q":
            return float(self.payer["turnover"] or 0) <= ts.GOODS_LIMIT
        return False

    def judge(self, person: str, sec: str, evs: list[dict]) -> None:
        name = evs[0]["party"]
        pan = self.pan(name)
        live = []
        for e in evs:
            row = tr.rate_on(self.rates, sec, e["v"]["date"])
            rule = _rule_for(self.rules, e["party"], sec, e["v"]["date"])
            if row is None or (rule and rule["rule"] == "exempt"):
                continue
            if sec == "194A" and re.search(r"\bbank\b", e["party"].lower()):
                continue  # interest to a bank bears no TDS
            normal = row["ind"] if pan and pan[3] in "PH" else row["other"]
            rate = normal
            if rule and rule["rule"] == "lower" and rule.get("rate") is not None:
                rate = float(rule["rate"])
            elif not pan:
                rate = max(normal, tr.NO_PAN_GOODS if sec == "194Q" else tr.NO_PAN)
            e.update(row=row, rate=rate, normal=normal, liable=0.0, due=0.0, short=0.0, over=0.0)
            live.append(e)
        if not live:
            return
        # what bears TDS
        cum = 0.0
        month: dict[str, float] = defaultdict(float)
        crossed = False
        for i, e in enumerate(live):
            row, m = e["row"], e["v"]["date"][:7]
            before, cum = cum, cum + e["base"]
            month[m] += e["base"]
            e["to_date"] = r2(month[m] if row["period"] == "month" else cum)
            if row["excess"]:
                e["liable"] = max(0.0, cum - row["limit"]) - max(0.0, before - row["limit"])
            elif row["period"] == "month":
                pass  # below, once the whole month is known
            elif crossed or cum > row["limit"]:
                if not crossed:
                    for x in live[:i]:
                        x["liable"] = x["base"]
                crossed, e["liable"] = True, e["base"]
            elif row["single"] and e["base"] > row["single"]:
                e["liable"] = e["base"]
        for e in live:
            if e["row"]["period"] == "month" and not e["row"]["excess"] and month[e["v"]["date"][:7]] > e["row"]["limit"]:
                e["liable"] = e["base"]
        # TDS on the entry itself
        spare: list[dict] = []
        for e in live:
            e["due"] = e["liable"] * e["rate"] / 100
            gap = e["due"] - e["tds"]
            if e["base"] < 0:  # a debit note or reversal: what it takes off is set against the rest, never flagged itself
                if gap < 0:
                    spare.append({"left": -gap, "from": None})
                elif gap > 0:
                    e["short"] = 0.0
                continue
            if not e["liable"]:
                continue
            if e["fams"] and e["tds"] > 0 and tr.family(sec) not in e["fams"]:
                e["wrong"] = True
            if gap > TOL:
                in_cost = not e["gst"] and any(abs(e["tds"] - e["due"] / (1 + g / 100)) <= TOL for g in GST_RATES)
                e["short"] = 0.0 if e["tds"] > 0 and in_cost else gap  # GST with no credit is booked in the expense: TDS leaves it out
            elif gap < -TOL:
                on_gst = e["gst"] > 0 and abs(e["tds"] - (e["base"] + e["gst"]) * e["rate"] / 100) <= TOL
                if on_gst:
                    e["on_gst"] = -gap
                else:
                    e["over"] = -gap
                    spare.append({"left": -gap, "from": e})
        # TDS found elsewhere for the person
        for p in self.pool.get(person, []):
            if p["left"] > 0 and (not p["fams"] or tr.family(sec) in p["fams"]):
                spare.append(p)
        for e in live:
            for s in spare:
                if e["short"] <= TOL:
                    break
                use = min(s["left"], e["short"])
                if use > 0:
                    s["left"] -= use
                    e["short"] -= use
                    e["elsewhere"] = e.get("elsewhere", 0.0) + use
                    if s.get("from"):
                        s["from"]["over"] -= use
        self.report(name, pan, sec, live)

    def report(self, name: str, pan: str, sec: str, live: list[dict]) -> None:
        tot = self.summary.setdefault(sec, {"section": sec, "parties": 0, "amount": 0.0, "liable": 0.0, "due": 0.0, "deducted": 0.0, "shortfall": 0.0,
                                            "disallow": 0.0, "flags": 0})
        tot["parties"] += 1
        for e in live:
            v = e["v"]
            short = e["short"] if e["short"] > TOL else 0.0
            got = e["tds"] + e.get("elsewhere", 0.0)
            risk = 0.0 if e["asset"] or not e["due"] else e["liable"] * DISALLOW * min(1.0, short / e["due"])
            for k, x in (("amount", e["base"]), ("liable", e["liable"]), ("due", e["due"]), ("deducted", e["tds"]), ("shortfall", short), ("disallow", risk)):
                tot[k] = r2(tot[k] + x)
            data = {**e["doc"], "party": e["party"], "pan": pan, "section": tr.label(sec, v["date"]), "amount": r2(e["base"]), "year_total": e["to_date"],
                    "limit": e["row"]["limit"], "rate": _pct(e["rate"]), "due": r2(e["due"]), "deducted": r2(got), "shortfall": r2(short), "disallow": r2(risk)}
            key = f"{v['id']}:{sec}:{e['party']}"[:160]
            why = []
            if e["row"]["single"] and e["base"] > e["row"]["single"] and e["to_date"] <= e["row"]["limit"]:
                data["limit"] = e["row"]["single"]
            if not pan and e["rate"] != e["normal"]:
                why.append(f"No PAN on record, so {_pct(e['rate'])}% applies instead of {_pct(e['normal'])}%")
            if e["several"]:
                why.append("One entry for several parties; the amounts are shared in proportion")
            if e.get("wrong"):
                used = " / ".join(sorted(e["fams"]))
                self.found.append(_f("section", key, {**data, "used": used, "problem": "; ".join([f"Ledger is mapped to {tr.SECTIONS[sec][1]}", *why])},
                                     e["base"], short, v))
                tot["flags"] += 1
            elif short:
                if got <= TOL:
                    lim = e["row"]
                    over = (f"Over {_inr(data['limit'])} " + ("for one sum" if data["limit"] == lim["single"] else "in the month" if lim["period"] == "month"
                                                             else "in the year")) if data["limit"] else "No limit applies"
                    self.found.append(_f("not_deducted", key, {**data, "problem": "; ".join([over, *why])}, e["base"], short, v))
                else:
                    self.found.append(_f("short", key, {**data, "problem": "; ".join([f"Works out to {_pct(got / e['liable'] * 100)}%", *why])}, e["base"], short, v))
                tot["flags"] += 1
            if e.get("on_gst"):
                self.found.append(_f("on_gst", key, {**data, "excess": r2(e["on_gst"])}, e["base"], e["on_gst"], v))
                tot["flags"] += 1
            if e["over"] > TOL and not e.get("wrong"):
                self.found.append(_f("excess", key, {**data, "deducted": r2(e["tds"]), "excess": r2(e["over"]),
                                                     "problem": f"Works out to {_pct(e['tds'] / e['liable'] * 100)}%"}, e["base"], e["over"], v))
                tot["flags"] += 1
        if any(e["liable"] > 0 for e in live):
            for p in dict.fromkeys(e["party"] for e in live):
                i = self.info(p)
                g = i["gstin"][2:12] if len(i["gstin"]) == 15 else ""
                bad = (f"PAN {i['pan']} is not a valid PAN" if i["pan"] and not tr.pan_ok(i["pan"]) else "No PAN on record" if not i["pan"] and not g
                       else f"PAN in the GSTIN is {g}" if g and i["pan"] and g != i["pan"] else "")
                if bad and not any(f["check"] == "pan" and f["party"] == p for f in self.found):
                    amt = sum(e["base"] for e in live if e["party"] == p)
                    self.found.append(_f("pan", p.lower(), {"party": p, "pan": i["pan"], "gstin": i["gstin"], "section": tr.label(sec, self.to), "amount": r2(amt),
                                                            "problem": bad + ("" if i["pan"] or g else ". If you hold it, add it to the vendor and run again")}, amt))

    # ---- salary, foreign -----------------------------------------------------------------------------------------
    def warnings(self) -> None:
        row = tr.rate_on(self.rates, "192", self.to)
        limit = row["limit"] if row else 0
        for name, s in sorted(self.salary.items()):
            if not limit or s["amount"] <= limit or s["tds"] > TOL:
                continue
            why = ("No TDS found on this employee's salary entries" if name else
                   "Salary is booked without employee names and no TDS is deducted on it: check that nobody's pay is over the limit")
            data = {"party": name or "(not named)", "account": ", ".join(sorted(s["ledgers"])), "amount": r2(s["amount"]), "limit": limit, "deducted": r2(s["tds"]),
                    "problem": why}
            self.found.append(_f("salary", f"salary:{name.lower()}", data, s["amount"]))
        for name, o in sorted(self.overseas.items()):
            self.found.append(_f("foreign", f"foreign:{name.lower()}", {"party": name, "account": ", ".join(sorted(o["ledgers"])), "amount": r2(o["amount"]),
                                                                       "deducted": r2(o["tds"])}, o["amount"]))

    def run(self) -> tuple[list[dict], list[dict], list[str]]:
        self.split()
        skipped = set()
        for (person, sec), evs in sorted(self.events.items()):
            if self.skip(sec):
                skipped.add(sec)
                continue
            self.judge(person, sec, evs)
        self.warnings()
        if "194Q" in skipped:
            self.notes.append("Purchases of goods (194Q) were not checked: they apply only if last year's turnover was over 10 crore, and none is entered in Setup" if self.payer["turnover"] is None
                              else "194Q doesn't apply: last year's turnover was not over 10 crore")
        if "194T" in skipped:
            self.notes.append("194T was not checked: it applies only to a partnership firm or LLP")
        if self.loose:
            self.notes.append(f"{len(self.loose)} entries carry TDS but their expense ledger has no section in Setup, so they were not checked: {', '.join(self.loose[:5])}"
                              + (" and others" if len(self.loose) > 5 else ""))
        order = {c: i for i, c in enumerate(CODES)}
        weight: dict[tuple, float] = defaultdict(float)
        for f in self.found:
            weight[(f["check"], f["party"] or "")] += f["tax"]
        # the party with the most at stake first, its entries together by date
        self.found.sort(key=lambda f: (order[f["check"]], -weight[(f["check"], f["party"] or "")], f["party"] or "", f["doc_date"] or "", -f["amount"]))
        rows = [{**self.summary[s], "label": tr.SECTIONS[s][0], "cite": tr.label(s, self.to), "code": tr.SECTIONS[s][3] if self.to >= tr.NEW_ACT else ""}
                for s in tr.SECTIONS if s in self.summary]
        return self.found, rows, self.notes


def _pct(*rates: float) -> str:
    return " or ".join(dict.fromkeys(f"{round(float(r), 2):g}" for r in rates))


def _inr(n: float) -> str:
    """12,34,567: Indian digit grouping."""
    s = f"{int(round(n))}"
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    return ",".join([*re.findall(r"\d{1,2}(?=(?:\d{2})*$)", head), tail])


# ---- the run ---------------------------------------------------------------------------------------------------
def source_of(org: Org) -> str:
    return "tally" if org.provider == "tally" else "zoho"


def run(db: Session, run: AuditRun, progress) -> dict:
    from app.audit import tds_books as tb
    from app.zoho.connection import client_for

    org = db.get(Org, run.org_id)
    fy = fy_of(run.period_from.isoformat())
    st = ts.settings(org)
    leds = ts.ledgers(db, org)
    sections = {x["name"]: x["section"] for x in leds if x["section"]}
    saved = st.get("tds")

    def is_tds(name: str, group: str) -> bool:
        return name in saved if saved is not None else ts.is_tds_ledger(name, group)

    def fam(name: str) -> str | None:
        return (saved or {}).get(name) or tr.tds_family(name)

    end = min(run.period_to, date.today())
    if source_of(org) == "tally":
        progress(10, "Reading the vouchers kept from Tally")
        vs, rd, notes = tb.read_tally(db, org, run.period_from, end)
    else:
        vs, rd, notes = tb.read_zoho(db, org, client_for(db, org.id), run.period_from, end, is_tds, progress)
    progress(90, "Checking TDS")
    p = ts.payer(db, org, fy)
    if not ts.must_deduct(p):
        sections = {n: x for n, x in sections.items() if x == "192"}  # any employer deducts on salary
        notes.append("This individual or HUF was below the turnover limit last year, so only salary was checked. 194-IB and 194M can still apply.")
    rates = tr.table(db.get(Firm, org.firm_id).tds_rates)
    found, summary, more = Check(vs, sections, is_tds, fam, tb.parties(db, org), st.get("parties") or [], p, rates, end).run()
    notes += more
    fresh = [x["name"] for x in leds if x["suggested"] and not x["saved"]] if st.get("ledgers") else []
    if fresh:
        notes.append(f"{len(fresh)} ledger(s) were added since the mapping was saved and use the suggested section: {', '.join(fresh[:5])}")
    known = set(db.scalars(select(LedgerAccount.name).where(LedgerAccount.org_id == org.id)))
    unknown = sorted({ln["ledger"] for v in vs for ln in v["lines"] if ln["ledger"] and ln["ledger"] not in known})
    if unknown:
        notes.append(f"{len(unknown)} ledger(s) with entries this year aren't in the app, so they were not checked: {', '.join(unknown[:5])}"
                     + (" and others" if len(unknown) > 5 else "") + ". Sync the ledgers and run again; one that stays missing is inactive or deleted in the books.")
    if not vs:
        notes.append("No purchase, expense or journal entries were found for this year, so nothing was checked.")
    elif not sections:
        notes.append("No ledger has a TDS section in the setup, so nothing was checked.")
    if not any(is_tds(ln["ledger"], ln["group"]) for v in vs for ln in v["lines"]):
        notes.append("No TDS ledger was found in the entries read. If the books have one, tick it under TDS ledgers in the setup.")
    carried = save_findings(db, run, found, lambda r: r.period_from == run.period_from)
    checks = {c: {"count": 0, "amount": 0.0, "tax": 0.0} for c in CODES}
    for f in found:
        k = checks[f["check"]]
        k["count"] += 1
        k["amount"], k["tax"] = r2(k["amount"] + f["amount"]), r2(k["tax"] + f["tax"])
    stats = {"checks": checks, "tds_summary": summary, "notes": notes, "fy": fy, "source": source_of(org), "payer": p, "mapping_confirmed": st.get("confirmed"), "mapping": sections,
             "docs": {"entries": len(vs)}, "read": rd.read, "cached": rd.cached, "pending": rd.pending, "zoho_calls": rd.z.calls, "stopped": rd.stopped,
             "carried": carried, "zoho_url": books_url(db, org.id) if source_of(org) == "zoho" else None,
             "finished_at": datetime.now(timezone.utc).isoformat()}
    run.stats = stats
    run.status = "partial" if rd.stopped and rd.pending else "ready"
    return stats
