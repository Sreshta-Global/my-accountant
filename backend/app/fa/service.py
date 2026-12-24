"""The fixed asset register for a year: each asset's depreciation, the class totals, the Income Tax blocks, and how the
register compares with the books (the trial balance of the financial statements set)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.fa import engine
from app.fa.rates import CLASS_BLOCK, CLASS_LABELS, CLASSES, IT_BLOCKS, Rates
from app.fs.catalog import ACC_DEP, SUBS
from app.models import Client, FaAsset, FsSet

Z = Decimal(0)
D = Decimal
TOL = Decimal("1.00")  # differences up to a rupee are rounding
HEAD_OF = {c: SUBS[c][0] for c in CLASSES}  # ppe | intangible
MOVES = ("open_cost", "add", "ded", "close_cost", "open_dep", "dep", "dep_out", "close_dep")


def as_dict(a: FaAsset) -> dict:
    return {"id": a.id, "asset_no": a.asset_no, "name": a.name, "cls": a.cls, "it_block": a.it_block, "vendor": a.vendor,
            "bill_no": a.bill_no, "acquired": a.bill_date, "bill_date": a.bill_date, "put_to_use": a.put_to_use, "cost": a.cost, "units": a.units,
            "ledger_name": a.ledger_name, "source": a.source, "source_ref": a.source_ref, "opening": a.opening, "life": a.life,
            "residual": a.residual, "rate": a.rate, "disposal_date": a.disposal_date, "sale_value": a.sale_value,
            "overrides": a.overrides or {}, "note": a.note}


def assets_of(db: Session, org_id: int) -> list[FaAsset]:
    return list(db.scalars(select(FaAsset).where(FaAsset.org_id == org_id).order_by(FaAsset.bill_date, FaAsset.id)))


def settings_of(c: Client) -> dict:
    s = dict(c.fa_settings or {})
    s.setdefault("book_method", "slm")
    s.setdefault("book_rates", [])
    s.setdefault("it_rates", [])
    s.setdefault("it_opening", None)
    return s


def class_rate(cls: str, rates: Rates, on: date, method: str) -> Decimal | None:
    """The class's rate of depreciation (%) in force on the date: the Income Tax block rate, the WDV rate, or for straight
    line (100 - residual %) / life."""
    p = engine.book_params({"cls": cls}, rates, on, method)
    if p.get("rate") is not None:
        return D(p["rate"])
    if p.get("life"):
        return engine.r2((100 - D(p.get("residual") or 0)) / D(p["life"]))
    return None


def year_register(assets: list[dict], ys: date, ye: date, settings: dict) -> dict:
    """Asset by asset, class by class and block by block, for ys..ye."""
    rates = Rates(settings)
    method = settings.get("book_method", "slm")
    rows = []
    for a in assets:
        y = engine.book_year(a, ys, ye, rates, method)
        if y is None:
            continue
        rows.append({"asset": a, **y})
    classes = []
    for c in CLASSES:
        rs = [r for r in rows if r["asset"]["cls"] == c]
        if not rs:
            continue
        tot = {k: sum((r[k] for r in rs), Z) for k in MOVES}
        tot["nbv_open"] = tot["open_cost"] - tot["open_dep"]
        tot["nbv_close"] = tot["close_cost"] - tot["close_dep"]
        classes.append({"cls": c, "label": CLASS_LABELS[c], "head": HEAD_OF[c], "count": len(rs), "rate": class_rate(c, rates, ys, method),
                        **tot})
    total = {k: sum((c[k] for c in classes), Z) for k in (*MOVES, "nbv_open", "nbv_close")}
    it = engine.it_blocks(assets, ys, ye, rates, settings.get("it_opening"))
    for b in it["blocks"]:
        b["label"] = IT_BLOCKS.get(b["block"], b["block"])
    return {"from": ys, "to": ye, "method": method, "rows": rows, "classes": classes, "total": total, "it": it,
            "gain": sum((r["gain"] for r in rows if r["ded"]), Z)}


def register_for_set(db: Session, s: FsSet) -> dict:
    client = db.get(Client, s.client_id)
    st = settings_of(client)
    assets = [as_dict(a) for a in assets_of(db, s.org_id)]
    cur = year_register(assets, s.period_from, s.period_to, st)
    pri = year_register(assets, s.prior_from, s.prior_to, st) if s.prior_from and s.prior_to else None
    return {"settings": st, "assets": assets, "cur": cur, "pri": pri,
            "history": history(assets, s.period_from, s.period_to, st)}


MAX_YEARS = 20


def history(assets: list[dict], ys: date, ye: date, settings: dict) -> dict:
    """Every year from the oldest asset's to this one: for each asset its cost, depreciation and WDV at each year end.
    {"years": [{"from", "to", "label"}], "assets": {id: {year end ISO: {"cost", "add", "ded", "dep", "wdv"}}},
     "rates": {id: {"first", "now"}}, "classes": {cls: {year end ISO: {cost, dep, wdv}}}}"""
    rates = Rates(settings)
    method = settings.get("book_method", "slm")
    dates = [engine.acquired(a) for a in assets if engine.acquired(a)]
    if not dates:
        return {"years": [], "assets": {}, "rates": {}, "classes": {}}
    yrs = engine.years_upto(ys, ye, min(dates))[-MAX_YEARS:]
    years = [{"from": a, "to": b, "label": f"{a.year}-{str(b.year)[2:]}" if b.year != a.year else f"{a.year}"} for a, b in yrs]
    out, rt, cl = {}, {}, {}
    for a in assets:
        h = {r["to"].isoformat(): r for r in engine.book_history(a, ys, ye, rates, method)}
        row = {}
        for y in years:
            r = h.get(y["to"].isoformat())
            if not r:
                continue
            row[y["to"].isoformat()] = {"cost": r["close_cost"], "add": r["add"], "ded": r["ded"], "dep": r["dep"],
                                        "wdv": r["close_cost"] - r["close_dep"]}
            c = cl.setdefault(a["cls"], {}).setdefault(y["to"].isoformat(), {"cost": Z, "dep": Z, "wdv": Z})
            for k in c:
                c[k] += row[y["to"].isoformat()][k]
        out[a["id"]] = row
        use = engine.in_use_from(a)
        rt[a["id"]] = {"first": engine.book_params(a, rates, use, method)["rate"] if use else None,
                       "now": engine.book_params(a, rates, ys, method)["rate"]}
    return {"years": years, "assets": out, "rates": rt, "classes": cl}


# ---- the register against the books ---------------------------------------------------------------
def _ledger_sum(lgs: list[dict], subs: set[str], col: str) -> Decimal | None:
    """Sum of the mapped ledgers' balances (Dr +). col: cur / open (the day before the year) / pri. None if not known."""
    rows = [lg for lg in lgs if lg.get("sub") in subs]
    if col == "open":
        if any(lg.get("open") is None for lg in rows):
            vals = [lg.get("open") if lg.get("open") is not None else lg.get("pri") for lg in rows]
        else:
            vals = [lg["open"] for lg in rows]
        return sum((D(str(v or 0)) for v in vals), Z)
    return sum((D(str(lg.get(col) or 0)) for lg in rows), Z)


def checks(reg: dict, lgs: list[dict], has_tb: bool) -> list[dict]:
    """What doesn't agree between the register (this year) and the trial balance, each with what can be done about it."""
    if not has_tb:
        return []
    cur = reg["cur"]
    out = []
    by = {c["cls"]: c for c in cur["classes"]}
    mapped_classes = {lg["sub"] for lg in lgs if lg.get("sub") in CLASSES}
    for c in CLASSES:
        if c not in by and c not in mapped_classes:
            continue
        f = by.get(c, {})
        for col, label, far in (("open", f"Cost at {cur['from']:%d-%b-%Y}", f.get("open_cost", Z)),
                                ("cur", f"Cost at {cur['to']:%d-%b-%Y}", f.get("close_cost", Z))):
            books = _ledger_sum(lgs, {c}, col)
            if books is not None and abs(books - far) > TOL:
                out.append({"id": f"cost:{c}:{col}", "kind": "cost", "cls": c, "head": HEAD_OF[c], "what": f"{CLASS_LABELS[c]}: {label}",
                            "far": far, "books": books, "diff": books - far,
                            "actions": (["balancing_item"] if books > far else []) + ["edit"],
                            "hint": ("The books have more than the register: an asset may be missing, or was bought before "
                                     "the register starts." if books > far else
                                     "The register has more than the books: an asset may be in the register twice, or was "
                                     "sold or written off in the books.")})
    for head in ("ppe", "intangible"):
        heads_cls = [c for c in cur["classes"] if c["head"] == head]
        acc_sub = ACC_DEP[head]
        has_acc = any(lg.get("sub") == acc_sub for lg in lgs)
        if not heads_cls and not has_acc:
            continue
        word = "depreciation" if head == "ppe" else "amortisation"
        far_open = sum((c["open_dep"] for c in heads_cls), Z)
        far_close = sum((c["close_dep"] for c in heads_cls), Z)
        books_open = -(_ledger_sum(lgs, {acc_sub}, "open") or Z)
        books_close = -(_ledger_sum(lgs, {acc_sub}, "cur") or Z)
        if abs(books_open - far_open) > TOL:
            out.append({"id": f"open_dep:{head}", "kind": "open_dep", "head": head,
                        "what": f"Accumulated {word} at {cur['from']:%d-%b-%Y}", "far": far_open, "books": books_open,
                        "diff": books_open - far_open, "actions": ["use_books"] if heads_cls else [],
                        "hint": "The register works it out from each asset's date and the rates; the books have their own figure."})
        if abs(books_close - far_close) > TOL:
            out.append({"id": f"close_dep:{head}", "kind": "close_dep", "head": head,
                        "what": f"Accumulated {word} at {cur['to']:%d-%b-%Y}", "far": far_close, "books": books_close,
                        "diff": books_close - far_close, "actions": [],
                        "hint": "This follows from the opening figure and the charge for the year above."})
    far_dep = cur["total"]["dep"]
    books_dep = _ledger_sum(lgs, {"dep"}, "cur") or Z
    if abs(books_dep - far_dep) > TOL:
        out.append({"id": "dep", "kind": "dep", "what": "Depreciation and amortisation for the year", "far": far_dep,
                    "books": books_dep, "diff": books_dep - far_dep,
                    "actions": ["use_books"] if far_dep or books_dep else [],
                    "hint": "Use the books' figure (spread over the assets), or keep the register's own figure. The "
                            "register never changes the books."})
    return out


def _spread(total: Decimal, weights: list[tuple[int, Decimal]]) -> dict[int, Decimal]:
    """total shared in proportion to the weights (rounded; the last takes the rounding)."""
    w = sum((x for _, x in weights), Z)
    if not weights:
        return {}
    if w == 0:
        weights = [(i, D(1)) for i, _ in weights]
        w = D(len(weights))
    out, left = {}, total
    for n, (i, x) in enumerate(weights):
        v = left if n == len(weights) - 1 else engine.r2(total * x / w)
        out[i] = v
        left -= v
    return out


def use_books(db: Session, s: FsSet, check: dict, reg: dict) -> list[dict]:
    """Keep the books' figure in the register: written on each asset as an override for this year end. Returns the changes."""
    ye = s.period_to.isoformat()
    rows = reg["cur"]["rows"]
    if check["kind"] == "open_dep":
        rs = [r for r in rows if r["asset"]["cls"] in CLASSES and HEAD_OF[r["asset"]["cls"]] == check["head"] and r["open_cost"]]
        shares = _spread(D(str(check["books"])), [(r["asset"]["id"], r["open_dep"] or r["open_cost"]) for r in rs])
        field = "open_dep"
    elif check["kind"] == "dep":
        rs = [r for r in rows if r["open_cost"] or r["add"]]
        shares = _spread(D(str(check["books"])), [(r["asset"]["id"], r["dep"]) for r in rs])
        field = "dep"
    else:
        raise ValueError("Only accumulated depreciation and the charge for the year can be taken from the books")
    changes = []
    for a in db.scalars(select(FaAsset).where(FaAsset.id.in_(list(shares) or [0]))):
        ov = dict(a.overrides or {})
        y = dict(ov.get(ye) or {})
        before = y.get(field)
        y[field] = str(shares[a.id])
        ov[ye] = y
        a.overrides = ov
        changes.append({"asset": a.asset_no, "field": field, "from": before, "to": y[field]})
    db.flush()
    return changes


def next_asset_no(db: Session, org_id: int) -> str:
    n = 0
    for no in db.scalars(select(FaAsset.asset_no).where(FaAsset.org_id == org_id)):
        digits = "".join(ch for ch in no if ch.isdigit())
        if digits:
            n = max(n, int(digits))
    return f"FA-{n + 1:04d}"


def balancing_item(db: Session, s: FsSet, check: dict, user_id: int) -> FaAsset:
    c, col = check["cls"], check["id"].split(":")[2]
    diff = D(str(check["diff"]))
    when = s.period_from - timedelta(days=1) if col == "open" else s.period_to
    a = FaAsset(firm_id=s.firm_id, client_id=s.client_id, org_id=s.org_id, asset_no=next_asset_no(db, s.org_id),
                name=f"{CLASS_LABELS[c]}: difference as per books", cls=c, bill_date=when, put_to_use=when, cost=diff,
                source="manual", note="Added so the register agrees with the books; replace with the actual assets when known.",
                created_by=user_id)
    db.add(a)
    db.flush()
    return a


def ppe_split(reg: dict, ppe: dict) -> dict:
    """Depreciation class by class for the fixed asset schedule, where the register agrees with the books' totals for the
    year (and last year, if shown). {head: {cls: {"cur": {open, add, ded, close}, "pri": {...}}}}"""
    out = {}
    for head, p in (ppe or {}).items():
        dep = p.get("dep") or {}
        split, ok = {}, True
        for col in ("cur", "pri"):
            yr = reg.get(col)
            if col == "pri" and not p.get("prior_known"):
                continue
            if not yr:
                ok = False
                break
            cls = [c for c in yr["classes"] if c["head"] == head]
            close = sum((c["close_dep"] for c in cls), Z)
            if abs(close - D(str((dep.get(col) or {}).get("close", 0)))) > TOL:
                ok = False
                break
            for c in cls:
                split.setdefault(c["cls"], {})[col] = {"open": c["open_dep"], "add": c["dep"], "ded": c["dep_out"],
                                                       "close": c["close_dep"]}
        if ok and split:
            out[head] = split
    return out


__all__ = ["CLASS_BLOCK", "register_for_set", "checks", "use_books", "balancing_item", "ppe_split", "year_register"]
