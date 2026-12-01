"""Depreciation worked out asset by asset (Companies Act: SLM or WDV) and block by block (Income Tax: WDV).

An asset here is a plain dict: cost, acquired (bill date), put_to_use, cls, it_block, disposal_date, sale_value, opening
({"as_at", "acc_dep"} given for assets brought in with their accumulated depreciation), overrides ({year end ISO:
{"open_dep", "dep"}} where the user chose the books' figure), and optionally life / residual / rate of its own.

Book depreciation is rebuilt year by year from the date the asset was put to use (or from the opening figure), with the
life, residual value or rate in force for each year, pro rata by days; a change of life applies to the carrying amount
over the remaining life (Schedule II, note 7)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.fa.rates import CLASS_BLOCK, Rates

Z = Decimal(0)
D = Decimal
P2 = Decimal("0.01")


def r2(x: Decimal) -> Decimal:
    return x.quantize(P2, rounding=ROUND_HALF_UP)


def dt(v) -> date | None:
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def add_years(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:
        return d.replace(year=d.year + n, day=28)


def years_upto(ys: date, ye: date, since: date) -> list[tuple[date, date]]:
    """The years (same length and alignment as ys..ye) from the one holding `since` up to ys..ye, oldest first."""
    out = [(ys, ye)]
    while out[0][0] > since:
        a, b = out[0]
        out.insert(0, (add_years(a, -1), a - timedelta(days=1)))
        if len(out) > 120:
            break
    return out


def _days(a: date, b: date) -> int:
    return (b - a).days + 1 if b >= a else 0


def acquired(a: dict) -> date | None:
    return dt(a.get("acquired")) or dt(a.get("put_to_use"))


def in_use_from(a: dict) -> date | None:
    return dt(a.get("put_to_use")) or dt(a.get("acquired"))


def book_params(a: dict, rates: Rates, on: date, method: str = "slm") -> dict:
    if method == "it":  # Income Tax only: the block's rate in force for the year, on each asset's own WDV
        p = {"life": None, "residual": Z, "rate": rates.it(block_of(a), on), "from": None}
        if a.get("rate") not in (None, ""):
            p["rate"] = D(str(a["rate"]))
        return p
    p = rates.book(a["cls"], on)
    for k in ("life", "residual", "rate"):
        if a.get(k) not in (None, ""):
            p[k] = D(str(a[k]))
    return p


def book_history(a: dict, ys: date, ye: date, rates: Rates, method: str) -> list[dict]:
    """Every year's book figures for the asset, oldest first, ending with ys..ye (years the asset didn't exist are left out)."""
    cost = D(str(a["cost"]))
    acq, use, gone = acquired(a), in_use_from(a), dt(a.get("disposal_date"))
    if acq is None:
        return []
    op = a.get("opening") or {}
    as_at = dt(op.get("as_at"))
    acc = D(str(op.get("acc_dep") or 0)) if as_at else Z
    start = add_years(as_at, 0) + timedelta(days=1) if as_at else min(acq, use or acq)
    ov = a.get("overrides") or {}
    first = book_params(a, rates, use or acq, method)
    out = []
    for (s, e) in years_upto(ys, ye, start):
        if e < acq and not as_at:
            continue
        if as_at and e <= as_at:
            continue
        if gone and gone < s:
            break
        row = {"from": s, "to": e, "open_cost": cost if acq < s else Z, "add": cost if s <= acq <= e else Z,
               "ded": Z, "open_dep": acc, "dep": Z, "dep_out": Z, "sale": Z, "gain": Z, "note": None}
        o = ov.get(e.isoformat()) or {}
        if o.get("open_dep") not in (None, ""):
            row["open_dep"] = acc = D(str(o["open_dep"]))
            row["note"] = "opening as per books"
        p = book_params(a, rates, s, method)
        resid = r2(cost * p["residual"] / 100)
        depreciable = cost - resid
        lo = max(s, use) if use else None
        hi = min(e, gone - timedelta(days=1)) if gone and gone <= e else e
        days = _days(lo, hi) if lo else 0
        dep = Z
        if method == "it":
            # the Income Tax way, asset by asset: no depreciation in the year of sale; in the year first put to use,
            # half the rate if used for less than 180 days; otherwise the full rate, not pro rata
            if lo and not (gone and s <= gone <= e) and p["rate"]:
                first_year = s <= use <= e
                half = first_year and _days(use, e) < 180
                dep = (cost - acc) * p["rate"] / 100 / (2 if half else 1)
        elif days and (p["life"] or p["rate"]):
            year_days = _days(s, e)
            if method == "wdv":
                if p["rate"] is not None:
                    rate = p["rate"] / 100
                elif p["residual"] > 0:
                    rate = D(1) - D(str(float(p["residual"] / 100) ** (1 / float(p["life"]))))
                else:
                    rate = D(2) / p["life"]  # no residual value: double the straight-line rate
                dep = (cost - acc) * rate * days / year_days
                dep = min(dep, max(cost - acc - resid, Z))
            elif p["rate"] is not None:
                dep = min(cost * p["rate"] / 100 * days / year_days, max(depreciable - acc, Z))
            elif p["life"] == first["life"]:
                dep = min(depreciable / p["life"] * days / year_days, max(depreciable - acc, Z))
            else:  # the life was changed: what is left is spread over the remaining life
                end_of_life = add_years(use, int(p["life"])) - timedelta(days=1)
                frac = p["life"] - int(p["life"])
                if frac:
                    end_of_life += timedelta(days=int(frac * 365))
                rem = _days(lo, end_of_life)
                left = max(depreciable - acc, Z)
                dep = left if rem <= 0 else left * min(days, rem) / rem
        dep = r2(max(dep, Z))
        if o.get("dep") not in (None, ""):
            dep = r2(D(str(o["dep"])))
            if o.get("src") == "sheet":
                row["note"] = "as per uploaded register"
            else:
                row["note"] = "depreciation as per books" if not row["note"] else "opening and depreciation as per books"
        row["dep"] = dep
        acc = acc + dep
        if o.get("wdv") not in (None, "") and not (gone and s <= gone <= e):
            # the uploaded register's WDV for the year (it may carry a write-down the sheet shows as a deletion)
            w = r2(D(str(o["wdv"])))
            if abs((cost - acc) - w) > 1:
                acc = cost - w
                row["note"] = "as per uploaded register (WDV)"
        if gone and s <= gone <= e:
            row["ded"] = cost
            row["dep_out"] = acc
            row["sale"] = D(str(a.get("sale_value") or 0))
            row["gain"] = row["sale"] - (cost - acc)
            acc = Z
        row["close_cost"] = row["open_cost"] + row["add"] - row["ded"]
        row["close_dep"] = acc
        out.append(row)
    return out


def book_year(a: dict, ys: date, ye: date, rates: Rates, method: str) -> dict | None:
    """The asset's figures for ys..ye, or None when it was gone before the year or bought after it."""
    h = book_history(a, ys, ye, rates, method)
    if not h or h[-1]["to"] != ye:
        return None
    last = dict(h[-1])
    p = book_params(a, rates, ys, method)
    last["life"], last["residual"], last["rate"] = p["life"], p["residual"], p["rate"]
    last["rebuilt"] = not (a.get("opening") or {}).get("as_at")
    last["years"] = len(h)
    return last


def block_of(a: dict) -> str:
    return a.get("it_block") or CLASS_BLOCK.get(a["cls"], "plant")


def it_blocks(assets: list[dict], ys: date, ye: date, rates: Rates, opening: dict | None = None) -> dict:
    """Income Tax depreciation, block by block, for ys..ye.

    opening: {"from": first year start ISO, "wdv": {block: amount}} - last year's closing WDV from the tax computation,
    entered once; the blocks are rolled forward from there. Without it the blocks are rebuilt from the register (as if
    every asset ever held is in it), and the result says so.
    Assets join a block in the year they are put to use; those used for less than 180 days in that year get half the
    rate. Sales (moneys payable) come off the block; a block left with no assets gives a short-term capital gain or loss."""
    op = opening or {}
    op_from = dt(op.get("from"))
    use_dates = [in_use_from(a) for a in assets if in_use_from(a)]
    if op_from:
        start = op_from
    elif use_dates:
        start = min(use_dates)
    else:
        start = ys
    years = years_upto(ys, ye, start)
    if op_from:
        years = [y for y in years if y[0] >= op_from]
    blocks = sorted({block_of(a) for a in assets} | set((op.get("wdv") or {}).keys()))
    wdv = {b: D(str((op.get("wdv") or {}).get(b) or 0)) if op_from else Z for b in blocks}
    result = {"rebuilt": not op_from, "from": years[0][0] if years else ys, "blocks": []}
    for (s, e) in years:
        rows = []
        for b in blocks:
            rate = rates.it(b, s)
            members = [a for a in assets if block_of(a) == b]
            add_full = add_half = ded = Z
            items = []
            for a in members:
                u = in_use_from(a)
                if u and s <= u <= e:
                    if op_from and u < op_from:
                        continue
                    used = _days(u, e)
                    c = D(str(a["cost"]))
                    if used >= 180:
                        add_full += c
                    else:
                        add_half += c
                    items.append({"asset": a.get("id"), "name": a.get("name"), "date": u, "cost": c, "half": used < 180})
                g = dt(a.get("disposal_date"))
                if g and s <= g <= e:
                    ded += D(str(a.get("sale_value") or 0))
            left = [a for a in members if not (dt(a.get("disposal_date")) and dt(a.get("disposal_date")) <= e)
                    and in_use_from(a) and in_use_from(a) <= e]
            o = wdv.get(b, Z)
            full = o + add_full - ded
            half = add_half
            if full < 0:
                half, full = half + full, Z
            gain = Z
            if half < 0:
                gain, half = -half, Z
            ceased = not left and (o or add_full or add_half or ded) and members
            dep_full = dep_half = Z
            if ceased:
                gain -= full + half  # what is left of the block is a short-term capital loss
                full = half = Z
            else:
                dep_full = r2(full * rate / 100)
                dep_half = r2(half * rate / 200)
            close = full + half - dep_full - dep_half
            wdv[b] = close
            rows.append({"block": b, "rate": rate, "open": o, "add_full": add_full, "add_half": add_half, "ded": ded,
                         "before": full + half if not ceased else Z, "dep_full": dep_full, "dep_half": dep_half,
                         "dep": dep_full + dep_half, "close": close, "stcg": gain, "ceased": bool(ceased), "additions": items})
        result["blocks"] = rows
    return result
