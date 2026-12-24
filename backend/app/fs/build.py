"""Work the statements out from the mapped trial balance: sub-schedules, schedules (notes), Balance Sheet and P&L.

Everything is a plain structure that the screen shows and the Excel workbook turns into linked formulas:

  ledgers    [{key, name, code, type, sub, tb, adj, cur, pri}]       cur = tb + adj (debit positive)
  schedules  [{code, no, title, heads: [{head, title, subs: [{sub, label, ledgers: [...], cur, pri}], extras, cur, pri}], extras, cur, pri}]
  statements {"bs": ..., "pl": ...}; a statement is {"title", "layout": "vertical", "rows"} or
             {"title", "layout": "t", "left": rows, "right": rows, "left_title", "right_title"}
  a row      {"id", "kind": section|group|line|total|blank, "label", "no", "sched", "note", "calc", "expr", "cur", "pri"}
             sched: the figure is that schedule's total; calc: a worked-out figure (CALC below);
             expr: [(row id, coefficient)], the figure is that sum of rows of the same statement.

Stock: whatever Zoho booked for stock (purchases, cost of goods sold under inventory tracking, stock changes passed as
journals) is E. Shown as Purchases = E + closing stock - opening stock and Changes in inventories = opening - closing,
so the two always add back to what the books say. Opening stock is last year's closing inventories (the comparative
trial balance), unless typed in the set's settings; with neither, Purchases = E and a warning says why.
"""

from __future__ import annotations

from decimal import Decimal

from app.fs.catalog import ACC_DEP, BS_NATURES, HEADS, PPE_CLASSES, SCHEDULES, SIGN, SUBS, head_title, schedule_of_head, schedule_title

Z = Decimal(0)
COLS = ("cur", "pri")
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]
UNITS = {1: "₹", 100: "₹ in hundreds", 1000: "₹ in thousands", 100000: "₹ in lakhs", 1000000: "₹ in millions", 10000000: "₹ in crores"}


def D(v) -> Decimal:
    return Decimal(str(v or 0))


def _profit_head(fmt: str, entity_type: str | None, settings: dict, mapped_heads: set[str]) -> str:
    choice = settings.get("profit_to")
    if choice in ("reserves", "partner_current", "capital"):
        return choice
    if fmt == "schedule3":
        return "reserves"
    if entity_type == "proprietorship":
        return "capital"
    if fmt == "llp":
        return "partner_current"
    return "partner_current" if "partner_current" in mapped_heads else "capital"


def build(fmt: str, entity_type: str | None, ledgers: list[dict], settings: dict | None = None, has_prior: bool = False,
          partners: list[dict] | None = None) -> dict:
    """partners: the company's partners with their profit-sharing ratio and ledgers (see _partner_blocks)."""
    settings = settings or {}
    warnings: list[str] = []
    subs = {s: {"cur": Z, "pri": Z, "ledgers": []} for s in SUBS}
    unmapped = []
    for lg in ledgers:
        sub = lg.get("sub")
        if not sub or sub not in SUBS:
            if D(lg["cur"]) != 0 or D(lg["pri"]) != 0:
                unmapped.append(lg["key"])
            continue
        sign = SIGN[HEADS[SUBS[sub][0]][0]]
        row = {"key": lg["key"], "name": lg["name"], "code": lg.get("code"), "sign": sign,
               "cur": sign * D(lg["cur"]), "pri": sign * D(lg["pri"])}
        if SUBS[sub][0] in PPE_CLASSES:  # balances at the start of each year, for the fixed asset schedule
            row["open"] = sign * D(lg["open"]) if lg.get("open") is not None else None
            row["pri_open"] = sign * D(lg["pri_open"]) if lg.get("pri_open") is not None else None
        if row["cur"] == 0 and row["pri"] == 0 and not row.get("open") and not row.get("pri_open"):
            continue
        subs[sub]["ledgers"].append(row)
        for c in COLS:
            subs[sub][c] += row[c]
    heads = {h: {c: sum((subs[s][c] for s, (hh, _) in SUBS.items() if hh == h), Z) for c in COLS} for h in HEADS}
    mapped_heads = {h for h in HEADS if heads[h]["cur"] or heads[h]["pri"]}

    # ---- stock and profit ---------------------------------------------------------------------
    calc: dict[str, dict] = {}
    closing = {c: heads["inventories"][c] for c in COLS}
    opening: dict[str, Decimal | None] = {}
    typed = settings.get("opening_stock") or {}
    for c in COLS:
        if typed.get(c) not in (None, ""):
            opening[c] = D(typed[c])
        elif c == "cur" and has_prior:
            opening[c] = closing["pri"]
        else:
            opening[c] = None
    stock_booked = {c: heads["purchases"][c] + heads["cogs"][c] + heads["inv_change"][c] for c in COLS}
    for c in COLS:
        if opening[c] is None and (closing[c] or heads["cogs"][c] or heads["inv_change"][c]) and (c == "cur" or has_prior):
            warnings.append(f"Opening stock for the {'current' if c == 'cur' else 'previous'} year is not known "
                            f"({'load the previous year' if c == 'cur' else 'type it in the settings'}), so Purchases shows "
                            "everything booked for stock and Changes in inventories shows nil.")
    calc["closing_stock"] = {c: closing[c] for c in COLS}
    # the closing stock the stock workings use: nil while the opening stock is unknown, so that they still add up to the books
    calc["closing_face"] = {c: closing[c] if opening[c] is not None else Z for c in COLS}
    calc["opening_stock"] = {c: opening[c] if opening[c] is not None else Z for c in COLS}
    calc["opening_known"] = {c: opening[c] is not None for c in COLS}
    calc["opening_source"] = {c: ("typed" if typed.get(c) not in (None, "") else "prior" if opening[c] is not None else None) for c in COLS}
    calc["purchases"] = {c: stock_booked[c] + (closing[c] - opening[c] if opening[c] is not None else Z) for c in COLS}
    calc["inv_change"] = {c: (opening[c] - closing[c]) if opening[c] is not None else Z for c in COLS}
    income = {c: sum((heads[h][c] for h, (n, _) in HEADS.items() if n == "income"), Z) for c in COLS}
    expense = {c: sum((heads[h][c] for h, (n, _) in HEADS.items() if n == "expense"), Z) for c in COLS}
    calc["profit"] = {c: income[c] - expense[c] for c in COLS}
    profit_head = _profit_head(fmt, entity_type, settings, mapped_heads)

    # ---- schedules ------------------------------------------------------------------------------
    sched_of = schedule_of_head(fmt)
    schedules = []
    for code, hs in SCHEDULES[fmt]:
        sh = {"code": code, "title": schedule_title(fmt, code, entity_type), "heads": [], "extras": [], "cur": Z, "pri": Z}
        for h in hs:
            hd = {"head": h, "title": head_title(fmt, h, entity_type),
                  "subs": [{"sub": s, "label": lb, **subs[s]} for s, (hh, lb) in SUBS.items() if hh == h and subs[s]["ledgers"]],
                  "extras": [], "cur": heads[h]["cur"], "pri": heads[h]["pri"]}
            if h == profit_head:
                hd["extras"].append({"label": "Add: Profit / (loss) for the year", "calc": "profit", "coef": 1, **calc["profit"]})
                for c in COLS:
                    hd[c] += calc["profit"][c]
            sh["heads"].append(hd)
        if code == "partner_current" and fmt != "schedule3":
            blocks = _partner_blocks(partners or [], subs, calc["profit"] if profit_head == "partner_current" else None)
            if blocks:
                sh["partners"] = blocks
        if code == "purchases":
            sh["extras"] = [{"label": "Add: Closing stock", "calc": "closing_face", "coef": 1, **calc["closing_face"]},
                            {"label": "Less: Opening stock", "calc": "opening_stock", "coef": -1, **calc["opening_stock"]}]
        if code == "inv_change":
            sh["extras"] = [{"label": "Inventories at the beginning of the year", "calc": "opening_stock", "coef": 1, **calc["opening_stock"]},
                            {"label": "Less: Inventories at the end of the year", "calc": "closing_face", "coef": -1, **calc["closing_face"]}]
        for c in COLS:
            sh[c] = sum((hd[c] for hd in sh["heads"]), Z) + sum((e["coef"] * e[c] for e in sh["extras"]), Z)
        sh["nature"] = "bs" if any(HEADS[h][0] in BS_NATURES for h in hs) else "pl"
        schedules.append(sh)
    by_code = {s["code"]: s for s in schedules}

    # hide empty schedules; number the rest in the order the statements show them
    def used(code):
        s = by_code.get(code)
        return bool(s and (s["cur"] or s["pri"] or any(h["subs"] for h in s["heads"])))

    face = {"bs": BS_FACE[fmt], "pl": PL_FACE[fmt]}
    order = []
    for k in ("bs", "pl"):
        for code in _scheds_in(face[k]):
            if code not in order and used(code):
                order.append(code)
    first = 1 if fmt == "firm" else 3
    for i, code in enumerate(order):
        by_code[code]["no"] = first + i
    for s in schedules:
        s.setdefault("no", None)

    stray = [h for h in mapped_heads if h not in sched_of]
    for h in stray:
        names = [lg["name"] for s, (hh, _) in SUBS.items() if hh == h for lg in subs[s]["ledgers"]]
        warnings.append(f"{', '.join(names[:5])} {'is' if len(names) == 1 else 'are'} mapped to {HEADS[h][1]}, which a "
                        f"{'company' if fmt == 'schedule3' else 'LLP' if fmt == 'llp' else 'firm'} does not use; map "
                        f"{'it' if len(names) == 1 else 'them'} again")
        unmapped.extend(lg["key"] for s, (hh, _) in SUBS.items() if hh == h for lg in subs[s]["ledgers"])
    sub_vals = {k: {c: v[c] for c in COLS} for k, v in subs.items() if v["ledgers"]}
    st = {k: _statement(fmt, entity_type, face[k], by_code, calc, profit_head, k, sub_vals) for k in ("bs", "pl")}
    tb_diff = {c: sum((D(lg["cur"] if c == "cur" else lg["pri"]) for lg in ledgers), Z) for c in COLS}
    bs = st["bs"]
    diff = {c: _bs_total(bs, "assets", c) - _bs_total(bs, "liabilities", c) for c in COLS}
    if any(diff.values()):
        warnings.append("The Balance Sheet does not tally: " + ", ".join(
            f"{'this year' if c == 'cur' else 'last year'} by {diff[c]:,.2f}" for c in COLS if diff[c]))
    for h in ("cash", "trade_rec", "trade_pay", "inventories"):
        for s, (hh, lb) in SUBS.items():
            if hh != h:
                continue
            for lg in subs[s]["ledgers"]:
                if lg["cur"] < 0 and h not in ("trade_pay",) and s not in ("tr_provision",):
                    warnings.append(f"{lg['name']} has a credit balance of {-lg['cur']:,.2f} under {HEADS[h][1]}; "
                                    "Schedule III wants it shown as a liability (e.g. an overdrawn bank as a borrowing)")
                if lg["cur"] < 0 and h == "trade_pay":
                    warnings.append(f"{lg['name']} has a debit balance of {-lg['cur']:,.2f} under Trade payables; "
                                    "show it as an advance to suppliers")
    ppe = {h: _ppe(h, subs, has_prior) for h in PPE_CLASSES}
    ppe = {h: v for h, v in ppe.items() if v}
    return {"format": fmt, "ppe": ppe, "subs": {k: {c: v[c] for c in COLS} for k, v in subs.items() if v["ledgers"]},
            "heads": heads, "calc": calc, "schedules": [s for s in schedules if s["no"] is not None],
            "statements": st, "unmapped": unmapped, "profit_head": profit_head, "warnings": warnings,
            "checks": {"tb_difference": tb_diff, "bs_difference": diff, "unmapped": len(unmapped)}}


def _ppe(head: str, subs: dict, has_prior: bool) -> dict | None:
    """The fixed asset schedule for a head (PPE or intangibles): asset classes as columns; gross block, depreciation and
    net block over two years. Additions and deductions are each ledger's increase or decrease over the year; opening
    balances come from Zoho (the balance the day before the year starts) or, failing that, last year's closing."""
    def mv(rows, open_key, close_key, fallback=None):
        o = sum(((r[open_key] if r.get(open_key) is not None else (r[fallback] if fallback else Z)) for r in rows), Z)
        c = sum((r[close_key] for r in rows), Z)
        add = sum((max(r[close_key] - (r[open_key] if r.get(open_key) is not None else (r[fallback] if fallback else Z)), Z) for r in rows), Z)
        return {"open": o, "add": add, "ded": add - (c - o), "close": c}

    classes = []
    for sub, label in PPE_CLASSES[head]:
        rows = subs[sub]["ledgers"]
        if not rows:
            continue
        cur = mv(rows, "open", "cur", fallback="pri")
        pri = mv(rows, "pri_open", "pri")
        classes.append({"sub": sub, "label": label, "cur": cur, "pri": pri,
                        "ledgers": [{"key": r["key"], "name": r["name"], "sign": r["sign"]} for r in rows]})
    acc = [dict(r, cur=-r["cur"], pri=-r["pri"], open=-r["open"] if r.get("open") is not None else None,
                pri_open=-r["pri_open"] if r.get("pri_open") is not None else None) for r in subs[ACC_DEP[head]]["ledgers"]]
    if not classes and not acc:
        return None
    dep = {"cur": mv(acc, "open", "cur", fallback="pri"), "pri": mv(acc, "pri_open", "pri"),
           "ledgers": [{"key": r["key"], "name": r["name"], "sign": r["sign"]} for r in subs[ACC_DEP[head]]["ledgers"]]}
    tot = {c: {k: sum((x[c][k] for x in classes), Z) for k in ("open", "add", "ded", "close")} for c in COLS}
    prior_known = has_prior and any(r.get("pri_open") is not None for sub, _ in PPE_CLASSES[head] for r in subs[sub]["ledgers"])
    return {"head": head, "classes": classes, "total": tot, "dep": dep, "prior_known": prior_known,
            "net": {c: tot[c]["close"] - dep[c]["close"] for c in COLS}}


def _partner_blocks(partners: list[dict], subs: dict, profit: dict | None) -> list[dict] | None:
    """The partners' current accounts, partner by partner: each partner's own current account ledger (the balance in the
    books), their drawings ledger, their share of any current account or drawings ledger not picked for a partner, and
    their share of the profit. Only when every partner has a ratio and the ratios add up to 100."""
    ps = [p for p in partners if p.get("name")]
    if not ps or any(p.get("share") in (None, "") for p in ps) or sum(D(p["share"]) for p in ps) != 100:
        return None
    rows = [lg for s in ("pc_current", "pc_drawings") for lg in subs[s]["ledgers"]]
    own = {}
    for p in ps:
        for k in ("current_ledger", "drawings_ledger"):
            if p.get(k):
                own[p[k]] = p["name"]
    shared = [lg for lg in rows if lg["key"] not in own]
    out = []
    for p in ps:
        share = D(p["share"]) / 100
        lines = []
        for k, label in (("current_ledger", "Balance as per books"), ("drawings_ledger", "Less: Drawings")):
            lg = next((x for x in rows if x["key"] == p.get(k)), None)
            if lg:
                lines.append({"label": f"{label} ({lg['name']})", "ledger": lg, "coef": Decimal(1), "cur": lg["cur"], "pri": lg["pri"]})
        for lg in shared:
            lines.append({"label": f"Share of {lg['name']} ({D(p['share']).normalize():f}%)", "ledger": lg, "coef": share,
                          "cur": lg["cur"] * share, "pri": lg["pri"] * share})
        if profit is not None:
            lines.append({"label": f"Add: Share of profit / (loss) for the year ({D(p['share']).normalize():f}%)", "calc": "profit",
                          "coef": share, "cur": profit["cur"] * share, "pri": profit["pri"] * share})
        out.append({"name": p["name"], "share": str(D(p["share"])), "lines": lines,
                    "cur": sum((x["cur"] for x in lines), Z), "pri": sum((x["pri"] for x in lines), Z)})
    return out


def _bs_total(stmt: dict, side: str, c: str) -> Decimal:
    rows = stmt["rows"] if stmt["layout"] == "vertical" else stmt["left"] + stmt["right"]
    r = next((r for r in rows if r.get("id") == f"total_{side}"), None)
    return r[c] if r else Z


# ---- the face of each statement ----------------------------------------------------------------
# entries: ("section", label) | ("group", label or None, [items]) | ("line", no, sched) | ("total", id, label, [ids], side)
# items in a group: a schedule code, or ("sub", label, [codes]) for a sub-group like Schedule III's PPE block.
_S3_ASSETS = [
    ("section", "ASSETS"),
    ("group", "Non-current assets", [("sub", "Property, plant and equipment and intangible assets", ["ppe", "intangible", "cwip"]),
                                     "nc_inv", "dta", "lt_loans", "other_nca"]),
    ("group", "Current assets", ["c_inv", "inventories", "trade_rec", "cash", "st_loans", "other_ca"]),
    ("total", "total_assets", "TOTAL"),
]
_S3_LIAB = [
    ("group", "Non-current liabilities", ["lt_borrow", "dtl", "other_ltl", "lt_prov"]),
    ("group", "Current liabilities", ["st_borrow", "trade_pay", "other_cl", "st_prov"]),
    ("total", "total_liabilities", "TOTAL"),
]
BS_FACE = {
    "schedule3": [("section", "EQUITY AND LIABILITIES"), ("group", "Shareholders' funds", ["capital", "reserves", "warrants"]),
                  ("group", None, ["share_app"])] + _S3_LIAB + _S3_ASSETS,
    "llp": [("section", "CONTRIBUTION AND LIABILITIES"), ("group", "Partners' funds", ["capital", "partner_current", "reserves"])]
    + _S3_LIAB + _S3_ASSETS,
    "firm": "firm",  # built by _firm_bs
}
PL_FACE = {"schedule3": "s3", "llp": "llp", "firm": "firm"}


def _scheds_in(face) -> list[str]:
    if face == "firm":
        return ["capital", "partner_current", "reserves", "loans", "cl_prov", "fixed_assets", "investments", "current_assets",
                "revenue", "materials", "purchases", "direct_exp", "other_income", "employee", "finance", "depreciation", "other_exp",
                "partners", "exceptional", "tax"]
    if face == "llp":
        return ["revenue", "other_income", "materials", "purchases", "inv_change", "direct_exp", "employee", "finance", "depreciation",
                "other_exp", "exceptional", "extraordinary", "partners", "tax"]
    if face == "s3":
        return ["revenue", "other_income", "materials", "purchases", "inv_change", "employee", "finance", "partner_interest",
                "partner_remu", "depreciation", "other_exp", "exceptional", "tax"]
    out = []
    for e in face:
        if e[0] == "group":
            for it in e[2]:
                if isinstance(it, tuple):
                    out.extend(it[2])
                else:
                    out.append(it)
    return out


class _Rows:
    def __init__(self, by_code: dict, prefix: str = "r"):
        self.rows: list[dict] = []
        self.by = by_code
        self.n = 0
        self.prefix = prefix

    def add(self, kind, label, cur=Z, pri=Z, **kw) -> dict:
        self.n += 1
        r = {"id": kw.pop("id", f"{self.prefix}{self.n}"), "kind": kind, "label": label, "cur": cur, "pri": pri, **kw}
        self.rows.append(r)
        return r

    def sched(self, code, label=None, no=None, kind="line", level=1, force=False) -> dict | None:
        s = self.by.get(code)
        if not s or s.get("no") is None:
            if not force:
                return None
            return self.add(kind, label, Z, Z, no=no, level=level, id=f"s_{code}", keep=True)
        return self.add(kind, label or s["title"], s["cur"], s["pri"], sched=code, note=s["no"], no=no, level=level, id=f"s_{code}",
                        keep=force)

    def total(self, rid, label, parts: list[tuple[str, int]], kind="total", **kw) -> dict:
        ids = {r["id"]: r for r in self.rows}
        parts = [(i, k) for i, k in parts if i in ids]
        cur = sum((ids[i]["cur"] * k for i, k in parts), Z)
        pri = sum((ids[i]["pri"] * k for i, k in parts), Z)
        return self.add(kind, label, cur, pri, expr=parts, id=rid, **kw)

    def calc(self, name, label, calc, coef=1, **kw) -> dict:
        return self.add(kw.pop("kind", "line"), label, coef * calc[name]["cur"], coef * calc[name]["pri"], calc=name, coef=coef, **kw)


def _statement(fmt, entity_type, face, by_code, calc, profit_head, which, subs=None) -> dict:
    if which == "bs":
        if fmt == "firm":
            return _firm_bs(by_code, entity_type)
        if fmt == "llp":
            return _llp_bs(by_code)
        return _vertical_bs(face, by_code, fmt)
    if fmt == "firm":
        return _firm_pl(by_code, calc, entity_type, profit_head)
    if fmt == "llp":
        return _llp_pl(by_code, subs or {})
    return _vertical_pl(by_code, calc, fmt)


# ---- LLPs, laid out as LLP accounts usually are ---------------------------------------------------
def _llp_bs(by_code) -> dict:
    """I. Equity and liabilities: 1. Partners' funds ((a) partners' capital account: (i) contribution, (ii) current account;
    (b) reserves), 2. non-current and 3. current liabilities, each with its total; II. Assets likewise."""
    R = _Rows(by_code)
    has = lambda c: by_code.get(c, {}).get("no") is not None  # noqa: E731

    def group(n, title, items, total_id):
        present = [it for it in items if (isinstance(it, tuple) and any(has(c) for c in it[2])) or (not isinstance(it, tuple) and has(it))]
        if not present:
            return None
        R.add("group", f"{n}. {title}", level=0)
        ids, letter = [], 0
        for it in present:
            if isinstance(it, tuple):
                R.add("group", f"({chr(97 + letter)}) {it[1]}", level=1)
                for j, c in enumerate([c for c in it[2] if has(c)]):
                    ids.append(R.sched(c, f"({['i', 'ii', 'iii', 'iv'][j]}) {it[3].get(c, by_code[c]['title'])}", level=2)["id"])
            else:
                ids.append(R.sched(it, f"({chr(97 + letter)}) {by_code[it]['title']}", level=1)["id"])
            letter += 1
        return R.total(total_id, "Total", [(i, 1) for i in ids], kind="subtotal")["id"]

    R.add("section", "I. EQUITY AND LIABILITIES", level=0)
    parts, n = [], 0
    for title, items, tid in (
        ("Partners' funds", [("sub", "Partners' capital account", ["capital", "partner_current"],
                              {"capital": "Partners' contribution", "partner_current": "Partners' current account"}), "reserves"], "t_funds"),
        ("Non-current liabilities", ["lt_borrow", "dtl", "other_ltl", "lt_prov"], "t_ncl"),
        ("Current liabilities", ["st_borrow", "trade_pay", "other_cl", "st_prov"], "t_cl"),
    ):
        tid_ = group(n + 1, title, items, tid)
        if tid_:
            n += 1
            parts.append(tid_)
    R.total("total_liabilities", "TOTAL", [(i, 1) for i in parts])
    R.add("blank", "")
    R.add("section", "II. ASSETS", level=0)
    parts, n = [], 0
    for title, items, tid in (
        ("Non-current assets", [("sub", "Property, plant and equipment and intangible assets", ["ppe", "intangible", "cwip"],
                                 {"ppe": "Property, plant and equipment"}), "nc_inv", "dta", "lt_loans", "other_nca"], "t_nca"),
        ("Current assets", ["c_inv", "inventories", "trade_rec", "cash", "st_loans", "other_ca"], "t_ca"),
    ):
        tid_ = group(n + 1, title, items, tid)
        if tid_:
            n += 1
            parts.append(tid_)
    R.total("total_assets", "TOTAL", [(i, 1) for i in parts])
    return {"title": "Balance Sheet", "layout": "vertical", "rows": R.rows}


def _llp_pl(by_code, subs) -> dict:
    """Income I-III, expenses IV, then V-XIII: exceptional and extraordinary items and partners' remuneration come below
    the profit line, then tax: current, earlier years, deferred."""
    R = _Rows(by_code)
    R.add("section", "INCOME", level=0)
    R.sched("revenue", "Revenue from operations", no="I", force=True, level=0)
    R.sched("other_income", "Other income", no="II", force=True, level=0)
    R.total("total_income", "TOTAL INCOME (I + II)", [("s_revenue", 1), ("s_other_income", 1)], no="III")
    R.add("group", "EXPENSES", no="IV", level=0)
    ids, letter = [], 0
    for c in ["materials", "purchases", "inv_change", "direct_exp", "employee", "finance", "depreciation", "other_exp"]:
        if by_code.get(c, {}).get("no") is None:
            continue
        ids.append(R.sched(c, f"({chr(97 + letter)}) {by_code[c]['title']}", level=1)["id"])
        letter += 1
    R.total("total_expenses", "TOTAL EXPENSES (IV)", [(i, 1) for i in ids])
    R.total("pbe", "Profit / (loss) before exceptional and extraordinary items, partners' remuneration and tax (III - IV)",
            [("total_income", 1), ("total_expenses", -1)], no="V")
    R.sched("exceptional", "Exceptional items", no="VI", level=0, force=True)
    R.total("pbx", "Profit / (loss) before extraordinary items, partners' remuneration and tax (V - VI)",
            [("pbe", 1), ("s_exceptional", -1)], no="VII")
    R.sched("extraordinary", "Extraordinary items", no="VIII", level=0, force=True)
    R.total("pbr", "Profit / (loss) before partners' remuneration and tax (VII - VIII)", [("pbx", 1), ("s_extraordinary", -1)], no="IX")
    R.sched("partners", "Partners' remuneration and interest", no="X", level=0, force=True)
    R.total("pbt", "Profit / (loss) before tax (IX - X)", [("pbr", 1), ("s_partners", -1)], no="XI")
    R.add("group", "Tax expense", no="XII", level=0)
    tax = by_code.get("tax") or {}
    tids = []
    for j, (sub, lb) in enumerate((("tax_current", "Current tax"), ("tax_earlier", "Excess / short provision of tax relating to earlier years"),
                                   ("tax_deferred", "Deferred tax charge / (benefit)"))):
        v = subs.get(sub) or {"cur": Z, "pri": Z}
        r = R.add("line", f"({chr(97 + j)}) {lb}", v["cur"], v["pri"], subref=sub, level=1, keep=True,
                  note=tax.get("no") if v["cur"] or v["pri"] else None, note_sched="tax" if v["cur"] or v["pri"] else None)
        tids.append(r["id"])
    R.total("total_tax", "Total tax expense (XII)", [(i, 1) for i in tids], kind="subtotal")
    R.total("profit", "Profit / (loss) for the year (XI - XII)", [("pbt", 1), ("total_tax", -1)], no="XIII", defines="profit")
    return {"title": "Profit and Loss Account", "layout": "vertical", "rows": R.rows}


def _vertical_bs(face, by_code, fmt) -> dict:
    R = _Rows(by_code)
    side = "liabilities"
    lines = {"liabilities": [], "assets": []}
    roman = 0
    for e in face:
        if e[0] == "section":
            side = "assets" if e[1] == "ASSETS" else "liabilities"
            R.add("section", e[1], level=0)
            roman = 0
        elif e[0] == "group":
            items = []
            for it in e[2]:
                if isinstance(it, tuple):
                    items.extend(c for c in it[2] if by_code.get(c, {}).get("no") is not None)
                elif by_code.get(it, {}).get("no") is not None:
                    items.append(it)
            if not items:
                continue
            roman += 1
            if e[1]:
                R.add("group", e[1], no=f"({roman})", level=0)
            letter = 0
            for it in e[2]:
                if isinstance(it, tuple):
                    present = [c for c in it[2] if by_code.get(c, {}).get("no") is not None]
                    if not present:
                        continue
                    R.add("group", f"({chr(97 + letter)}) {it[1]}", level=1)
                    letter += 1
                    for j, c in enumerate(present):
                        r = R.sched(c, f"({['i', 'ii', 'iii', 'iv'][j]}) {by_code[c]['title']}", level=2)
                        lines[side].append(r["id"])
                    continue
                if by_code.get(it, {}).get("no") is None:
                    continue
                label = f"({chr(97 + letter)}) {by_code[it]['title']}" if e[1] else f"({roman}) {by_code[it]['title']}"
                r = R.sched(it, label, level=1 if e[1] else 0)
                letter += 1
                lines[side].append(r["id"])
        elif e[0] == "total":
            sd = "assets" if e[1] == "total_assets" else "liabilities"
            R.total(e[1], e[2], [(i, 1) for i in lines[sd]])
    title = "Balance Sheet"
    return {"title": title, "layout": "vertical", "rows": R.rows}


def _vertical_pl(by_code, calc, fmt) -> dict:
    R = _Rows(by_code)
    R.sched("revenue", "Revenue from operations", no="I", force=True, level=0)
    R.sched("other_income", "Other income", no="II", force=True, level=0)
    R.total("total_income", "Total income (I + II)", [("s_revenue", 1), ("s_other_income", 1)], no="III")
    R.add("group", "Expenses", no="IV", level=0)
    exp_codes = ["materials", "purchases", "inv_change", "employee", "finance"]
    if fmt == "llp":
        exp_codes += ["partner_interest", "partner_remu"]
    exp_codes += ["depreciation", "other_exp"]
    ids = []
    for c in exp_codes:
        r = R.sched(c, level=1)
        if r:
            ids.append(r["id"])
    R.total("total_expenses", "Total expenses (IV)", [(i, 1) for i in ids])
    R.total("pbe", "Profit / (loss) before exceptional items and tax (III - IV)", [("total_income", 1), ("total_expenses", -1)], no="V")
    has_exc = R.sched("exceptional", "Exceptional items", no="VI", level=0)
    last, n = "pbe", 5  # ROMAN[n] is the next number
    if has_exc:
        R.total("pbt", "Profit / (loss) before tax (V - VI)", [("pbe", 1), ("s_exceptional", -1)], no="VII")
        last, n = "pbt", 7
    tax = R.sched("tax", "Tax expense", no=ROMAN[n], level=0)
    if tax:
        R.total("profit", f"Profit / (loss) for the year ({ROMAN[n - 1]} - {ROMAN[n]})", [(last, 1), ("s_tax", -1)], no=ROMAN[n + 1],
                defines="profit")
    else:
        R.total("profit", "Profit / (loss) for the year", [(last, 1)], no=ROMAN[n], defines="profit")
    if fmt == "llp":
        R.total("to_partners", "Profit / (loss) transferred to partners' accounts", [("profit", 1)], kind="line")
    return {"title": "Statement of Profit and Loss", "layout": "vertical", "rows": R.rows}


# ---- partnership firms and proprietorships -----------------------------------------------------
def _firm_bs(by_code, entity_type) -> dict:
    """Both layouts are worked out; the set's settings pick which one is shown and printed."""
    L = _Rows(by_code, "l")
    left = [L.sched(c, level=0) for c in ("capital", "partner_current", "reserves", "loans", "cl_prov")]
    L.total("total_liabilities", "TOTAL", [(r["id"], 1) for r in left if r])
    Rr = _Rows(by_code, "r")
    right = [Rr.sched(c, level=0) for c in ("fixed_assets", "investments", "current_assets")]
    Rr.total("total_assets", "TOTAL", [(r["id"], 1) for r in right if r])
    t = {"title": "Balance Sheet", "layout": "t", "left_title": "Liabilities", "right_title": "Assets", "left": L.rows, "right": Rr.rows}
    # vertical: sources of funds / application of funds, current liabilities taken off current assets
    V = _Rows(by_code)
    V.add("section", "SOURCES OF FUNDS", level=0)
    src = [V.sched(c, level=1) for c in ("capital", "partner_current", "reserves", "loans")]
    V.total("total_liabilities", "TOTAL", [(r["id"], 1) for r in src if r])
    V.add("section", "APPLICATION OF FUNDS", level=0)
    app = [V.sched(c, level=1) for c in ("fixed_assets", "investments")]
    ca = V.sched("current_assets", "Current assets, loans and advances (A)", level=1, force=True)
    cl = V.sched("cl_prov", "Less: Current liabilities and provisions (B)", level=1, force=True)
    nca = V.total("nca", "Net current assets (A - B)", [(ca["id"], 1), (cl["id"], -1)], kind="line", level=1)
    V.total("total_assets", "TOTAL", [(r["id"], 1) for r in app if r] + [(nca["id"], 1)])
    t["vertical"] = {"title": "Balance Sheet", "layout": "vertical", "rows": V.rows}
    return t


def _firm_pl(by_code, calc, entity_type, profit_head) -> dict:
    to = "capital account" if entity_type == "proprietorship" else (
        "partners' current accounts" if profit_head == "partner_current" else "partners' capital accounts")
    # Trading account, T-form: Dr (left) / Cr (right)
    L, Rr = _Rows(by_code, "l"), _Rows(by_code, "r")
    L.calc("opening_stock", "To Opening stock", calc, id="opening")
    for c, lb in (("materials", "To Raw materials consumed"), ("purchases", "To Purchases"), ("direct_exp", "To Direct expenses")):
        L.sched(c, lb, level=0)
    Rr.sched("revenue", "By Sales", force=True, level=0)
    Rr.calc("closing_face", "By Closing stock", calc, id="closing")
    dr = sum((r["cur"] for r in L.rows), Z), sum((r["pri"] for r in L.rows), Z)
    cr = sum((r["cur"] for r in Rr.rows), Z), sum((r["pri"] for r in Rr.rows), Z)
    gp = (cr[0] - dr[0], cr[1] - dr[1])
    l_ids = [(r["id"], 1) for r in L.rows]
    r_ids = [(r["id"], 1) for r in Rr.rows]
    # gross profit is the Cr less Dr; it sits on the left when positive and on the right (gross loss) when negative
    L.add("line", "To Gross profit c/d", max(gp[0], Z), max(gp[1], Z), id="gp_cd", gp="profit", expr_gp=[*r_ids, *[(i, -k) for i, k in l_ids]])
    Rr.add("line", "By Gross loss c/d", max(-gp[0], Z), max(-gp[1], Z), id="gl_cd", gp="loss", expr_gp=[*l_ids, *[(i, -k) for i, k in r_ids]])
    L.add("total", "", sum((r["cur"] for r in L.rows), Z), sum((r["pri"] for r in L.rows), Z), id="trading_total_l", sumall=True)
    Rr.add("total", "", sum((r["cur"] for r in Rr.rows), Z), sum((r["pri"] for r in Rr.rows), Z), id="trading_total_r", sumall=True)
    L.add("blank", "")
    Rr.add("blank", "")
    # Profit and Loss account
    L.add("line", "To Gross loss b/d", max(-gp[0], Z), max(-gp[1], Z), id="gl_bd", ref="gl_cd")
    Rr.add("line", "By Gross profit b/d", max(gp[0], Z), max(gp[1], Z), id="gp_bd", ref="gp_cd")
    start_l, start_r = len(L.rows) - 1, len(Rr.rows) - 1
    for c, lb in (("employee", "To Salaries and staff expenses"), ("finance", "To Finance costs"), ("depreciation", "To Depreciation"),
                  ("other_exp", "To Administrative, selling and other expenses"), ("exceptional", "To Exceptional items"),
                  ("partners", "To Interest and remuneration to partners"), ("tax", "To Income tax")):
        L.sched(c, lb, level=0)
    Rr.sched("other_income", "By Other income", level=0)
    pl_l = [(r["id"], 1) for r in L.rows[start_l:]]
    pl_r = [(r["id"], 1) for r in Rr.rows[start_r:]]
    np_ = calc["profit"]
    L.add("line", f"To Net profit transferred to {to}", max(np_["cur"], Z), max(np_["pri"], Z), id="np", gp="profit",
          expr_gp=[*pl_r, *[(i, -k) for i, k in pl_l]], defines="profit_pos")
    Rr.add("line", f"By Net loss transferred to {to}", max(-np_["cur"], Z), max(-np_["pri"], Z), id="nl", gp="loss",
           expr_gp=[*pl_l, *[(i, -k) for i, k in pl_r]], defines="profit_neg")
    L.add("total", "", sum((r["cur"] for r in L.rows[start_l:]), Z), sum((r["pri"] for r in L.rows[start_l:]), Z), id="pl_total_l",
          sumall=True)
    Rr.add("total", "", sum((r["cur"] for r in Rr.rows[start_r:]), Z), sum((r["pri"] for r in Rr.rows[start_r:]), Z), id="pl_total_r",
           sumall=True)
    title = "Trading and Profit and Loss Account"
    t = {"title": title, "layout": "t", "left_title": "Dr. Particulars", "right_title": "Cr. Particulars", "left": L.rows, "right": Rr.rows}

    # vertical form
    V = _Rows(by_code)
    V.sched("revenue", "Sales and operating income", force=True, level=0)
    V.add("group", "Less: Cost of sales", level=0)
    V.calc("opening_stock", "Opening stock", calc, id="v_open", level=1)
    cs = [("v_open", 1)]
    for c, lb in (("materials", "Add: Raw materials consumed"), ("purchases", "Add: Purchases"), ("direct_exp", "Add: Direct expenses")):
        r = V.sched(c, lb, level=1)
        if r:
            cs.append((r["id"], 1))
    V.calc("closing_face", "Less: Closing stock", calc, id="v_close", level=1)
    cs.append(("v_close", -1))
    V.total("cost_of_sales", "Cost of sales", cs, kind="line", level=1)
    V.total("gross_profit", "Gross profit", [("s_revenue", 1), ("cost_of_sales", -1)])
    oi = V.sched("other_income", "Add: Other income", level=0)
    V.add("group", "Less: Indirect expenses", level=0)
    ind = []
    for c, lb in (("employee", None), ("finance", None), ("depreciation", None), ("other_exp", None), ("exceptional", None)):
        r = V.sched(c, lb, level=1)
        if r:
            ind.append((r["id"], -1))
    before = [("gross_profit", 1)] + ([("s_other_income", 1)] if oi else []) + ind
    p = V.sched("partners", None, level=1)
    if p:
        V.total("np_before_partners", "Net profit before interest and remuneration to partners", before)
        before = [("np_before_partners", 1), (p["id"], -1)]
        p["label"] = "Less: Interest and remuneration to partners"
    tax = V.sched("tax", "Less: Income tax", level=1)
    if tax:
        before.append((tax["id"], -1))
    V.total("profit", f"Net profit / (loss) transferred to {to}", before, defines="profit")
    t["vertical"] = {"title": "Profit and Loss Account", "layout": "vertical", "rows": V.rows}
    return t


def _shown(rows: list[dict]) -> list[dict]:
    """Leave out lines that are nil in both years (a gross loss in a year of profit, a schedule with nothing in it)."""
    return [r for r in rows if not (r["kind"] == "line" and not r.get("keep") and r["cur"] == 0 and r["pri"] == 0)]


def for_layout(stmt: dict, layout: str) -> dict:
    """The firm statements carry both forms; pick the one the set prints."""
    if stmt.get("layout") == "t" and layout == "vertical" and "vertical" in stmt:
        stmt = stmt["vertical"]
    out = {k: v for k, v in stmt.items() if k != "vertical"}
    for side in ("rows", "left", "right"):
        if side in out:
            out[side] = _shown(out[side])
    return out


def plain(o):
    """Decimals to strings for JSON."""
    if isinstance(o, dict):
        return {k: plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [plain(v) for v in o]
    if isinstance(o, Decimal):
        return str(o.quantize(Decimal("0.01")))
    return o
