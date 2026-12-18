"""Settings-driven rules for marketplace documents, kept per company in Marketplace settings (EcoSettings.config):

  numbering   marketplace -> {"prefix", "suffix", "when": "clash" | "always"}: an invoice number Zoho already has for
              another order (marketplaces restart their numbers each year) is posted with the prefix / suffix
  warehouses  [{"code": "HYD", "gstin": "36..."}]: a warehouse / fulfilment-centre code (or the start of the invoice
              number) -> the seller GSTIN it ships under; the longest matching code wins
  states      {"keralam": "KL"}: more ship-to state spellings -> Zoho state code, on top of the built-in list
  rates       marketplace -> {"tds": 0.1, "tcs": 0.5}: percent of net taxable value, to check against the report
  lock_date   "YYYY-MM-DD": the books are closed up to this date; nothing dated on or before it is posted
"""

from __future__ import annotations

import re
from datetime import date

from app.export.zoho_bills import STATES

DEFAULT_RATES = {"tds": 0.1, "tcs": 0.5}
ZOHO_TO_GST = {v: k for k, v in STATES.items()}


def numbering(cfg: dict, marketplace: str | None) -> dict:
    n = (cfg.get("numbering") or {}).get(marketplace or "") or {}
    return {"prefix": (n.get("prefix") or "").strip(), "suffix": (n.get("suffix") or "").strip(),
            "when": n.get("when") if n.get("when") in ("clash", "always", "sequence") else "clash"}


def renamed(cfg: dict, marketplace: str | None, no: str) -> str | None:
    """The number with the marketplace's prefix / suffix, or None when none is set."""
    n = numbering(cfg, marketplace)
    if not (n["prefix"] or n["suffix"]):
        return None
    out = no
    if n["prefix"] and not out.startswith(n["prefix"]):
        out = n["prefix"] + out
    if n["suffix"] and not out.endswith(n["suffix"]):
        out = out + n["suffix"]
    return out[:100]


def warehouse_gstin(cfg: dict, code: str | None, doc_no: str | None) -> str | None:
    """The seller GSTIN for a warehouse code (or, failing that, the start of the invoice number)."""
    rows = [w for w in cfg.get("warehouses") or [] if (w.get("code") or "").strip() and len(w.get("gstin") or "") == 15]
    for text in (code, doc_no):
        t = (text or "").strip().upper()
        if not t:
            continue
        hits = [w for w in rows if t.startswith(w["code"].strip().upper())]
        if hits:
            return max(hits, key=lambda w: len(w["code"].strip()))["gstin"].upper()
    return None


def _key(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def state_from(cfg: dict, raw: str | None) -> str | None:
    """A ship-to state the built-in list didn't know, from the company's own list: GST state code ('32') or None."""
    if not raw:
        return None
    extra = {_key(k): (v or "").strip().upper() for k, v in (cfg.get("states") or {}).items()}
    z = extra.get(_key(raw))
    if not z:
        return None
    if z in ZOHO_TO_GST:
        return ZOHO_TO_GST[z]
    return z.zfill(2) if z.isdigit() and z.zfill(2) in STATES else None


def lock_date(cfg: dict) -> date | None:
    v = cfg.get("lock_date")
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def locked(cfg: dict, when: date | None) -> str | None:
    lk = lock_date(cfg)
    if lk and when and when <= lk:
        return (f"Dated {when.isoformat()}, on or before the books-locked date {lk.isoformat()} (Marketplace settings): "
                "not posted, handle it by hand")
    return None


def rates(cfg: dict, marketplace: str | None) -> dict:
    from app.sales.eco_formats import OWN_SITES

    r = (cfg.get("rates") or {}).get(marketplace or "") or {}
    base = {k: 0.0 for k in DEFAULT_RATES} if marketplace in OWN_SITES else DEFAULT_RATES  # own website: no TCS / TDS
    return {k: float(r.get(k) if r.get(k) is not None else d) for k, d in base.items()}


# ---- product master ---------------------------------------------------------------------------------
# products: [{"key": SKU or product name, "item": Zoho item (name or id), "hsn": "33059090", "rate": "18" | "5" | "0" |
# "exempt" | "nil"}]. The GST rate of a marketplace or web-store line comes from here, not from the report (a web store
# can have a product wrongly marked not taxable). 0% is allowed only for a product the master marks 0 / exempt / nil.
EXEMPT = ("exempt", "nil", "nil rated", "nil-rated", "0")


def pkey(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def products(cfg: dict) -> dict:
    return {pkey(p.get("key")): p for p in cfg.get("products") or [] if pkey(p.get("key"))}


def product(cfg: dict, sku: str | None, name: str | None) -> dict | None:
    m = products(cfg)
    return m.get(pkey(sku)) if sku and pkey(sku) in m else (m.get(pkey(name)) if name else None)


def master_rate(p: dict) -> tuple[str | None, bool]:
    """(the rate as a slab string, exempt / nil?)"""
    r = str(p.get("rate") if p.get("rate") is not None else "").strip().lower().rstrip("%")
    if not r:
        return None, False
    if r in EXEMPT:
        return "0", True
    try:
        from decimal import Decimal

        return format(Decimal(r).normalize(), "f"), False
    except ArithmeticError:
        return None, False


def apply_products(cfg: dict, lines: list[dict], warnings: list[str]) -> list[dict]:
    """Each line's GST rate, HSN and Zoho item from the product master. A line whose report rate differs is posted at
    the master's rate on the same tax-inclusive amount (the document total stays the report's) and warned about."""
    from decimal import Decimal

    master = products(cfg)
    unknown = []
    out = []
    for ln in lines:
        ln = dict(ln)
        p = product(cfg, ln.get("sku"), ln.get("name"))
        if p is None:
            if master and (ln.get("sku") or ln.get("name")):
                unknown.append(ln.get("sku") or ln.get("name"))
            out.append(ln)
            continue
        ln["master"] = True
        if p.get("hsn") and not ln.get("hsn"):
            ln["hsn"] = re.sub(r"\D", "", str(p["hsn"]))
        if p.get("item"):
            ln["item"] = str(p["item"]).strip()
        rate, exempt = master_rate(p)
        if exempt:
            ln["exempt"] = True
        if rate is not None and Decimal(str(ln.get("rate") or 0)) != Decimal(rate):
            old = Decimal(str(ln.get("rate") or 0))
            taxable = Decimal(str(ln.get("taxable") or 0))
            gross = Decimal(str(ln["gross"])) if ln.get("gross") else taxable * (100 + old) / 100
            ln["taxable"] = str((gross * 100 / (100 + Decimal(rate))).quantize(Decimal("0.01")))
            ln["gross"] = str(gross.quantize(Decimal("0.01")))
            ln["rate"] = rate
            warnings.append(f"{ln.get('sku') or ln.get('name')}: the report charged {old.normalize()}% GST, the product master says "
                            f"{rate}%: posted at {rate}% on the same amount")
        out.append(ln)
    if unknown:
        warnings.append(f"Not in the product master: {', '.join(sorted(set(map(str, unknown))))[:300]} (rate and HSN as the report gives)")
    return out


def zero_rate_problem(lines: list[dict]) -> str | None:
    """0% GST is allowed only where the product master says the item is exempt / nil-rated."""
    bad = [ln.get("sku") or ln.get("name") or "a line" for ln in lines
           if str(ln.get("rate") or "0") in ("0", "0.0", "0.00") and not ln.get("exempt") and str(ln.get("taxable") or "0") not in ("0", "0.00")]
    if not bad:
        return None
    return (f"0% GST on {', '.join(sorted(set(map(str, bad))))[:200]}: allowed only for an item the product master marks exempt "
            "or nil-rated. Add it with its GST rate in Sales › Marketplace settings › Products")


# ---- channel settings ---------------------------------------------------------------------------------
# channels: marketplace -> {"inclusive": true | false | null (the company's default), "date_column": a report column
# for the invoice date, "repeated_total": "auto" | "yes" | "no", "tolerance": rupees, "start_seq": first number of the
# app's own numbering (with numbering "when": "sequence"), "operators": {GSTIN: Zoho e-commerce operator name or id},
# "cod_account_id", "fee_account_id"}. The company-wide defaults: "inclusive_default" (true), "tolerance" (1).
def channel(cfg: dict, marketplace: str | None) -> dict:
    from decimal import Decimal

    c = (cfg.get("channels") or {}).get(marketplace or "") or {}
    inc = c.get("inclusive")
    tol = c.get("tolerance") if c.get("tolerance") not in (None, "") else cfg.get("tolerance")
    return {"inclusive": bool(cfg.get("inclusive_default", True)) if inc is None else bool(inc),
            "date_column": (c.get("date_column") or "").strip() or None,
            "repeated_total": c.get("repeated_total") if c.get("repeated_total") in ("yes", "no") else "auto",
            "tolerance": Decimal(str(tol)) if tol not in (None, "") else Decimal("1.00"),
            "start_seq": int(c["start_seq"]) if str(c.get("start_seq") or "").isdigit() else None,
            "operators": {str(k).strip().upper(): str(v).strip() for k, v in (c.get("operators") or {}).items() if str(v or "").strip()},
            "cod_account_id": c.get("cod_account_id"), "fee_account_id": c.get("fee_account_id"),
            "receipts": "day" if c.get("receipts") == "day" else "payout"}


def with_channel(fmt: dict, ch: dict) -> dict:
    """The format as this company reads it: its invoice-date column first, its repeated-total and tolerance rules."""
    import copy

    f = copy.deepcopy(fmt)
    if ch["date_column"]:
        for part in f.get("parts") or []:
            if "doc_date" in (part.get("fields") or {}) or not part.get("prepare"):
                cur = part.setdefault("fields", {}).get("doc_date")
                cur = [cur] if isinstance(cur, str) else list(cur or [])
                part["fields"]["doc_date"] = [ch["date_column"]] + [c for c in cur if c != ch["date_column"]]
    f["repeated_total"] = ch["repeated_total"]
    f["tolerance"] = str(ch["tolerance"])
    return f


def sequence_no(cfg: dict, marketplace: str | None, seq: int) -> str:
    n = numbering(cfg, marketplace)
    return f"{n['prefix']}{seq}{n['suffix']}"[:100]
