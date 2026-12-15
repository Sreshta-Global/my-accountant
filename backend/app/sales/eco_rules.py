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
            "when": n.get("when") if n.get("when") in ("clash", "always") else "clash"}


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
