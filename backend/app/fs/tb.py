"""Reading a trial balance: from Zoho's Trial Balance report (API) or from its Excel / CSV export.

Each row comes out as {"name", "code", "zoho_id", "type", "group", "debit", "credit"} with debit/credit as the
closing net balance (one of them zero). Group headings and "Total for ..." rows are left out. Nothing is guessed:
if a file has no debit/credit columns it is refused with the reason.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.ingest.parser import ProfileError, _norm, read_table

Q = Decimal("0.01")
SKIP_NAME = re.compile(r"^(total\b|grand total|net (debit|credit)\b|difference\b)", re.I)
# Zoho's report groups: a row of only text under these names is a heading, and its name is a hint of the type
GROUPS = {"assets", "liabilities", "equities", "equity", "income", "expense", "expenses", "current assets", "other current assets",
          "fixed assets", "other assets", "current liabilities", "other current liabilities", "long term liabilities",
          "non current liabilities", "other liabilities", "cost of goods sold", "other income", "other expense", "other expenses",
          "accounts receivable", "accounts payable", "bank", "cash", "stock", "non current assets", "deferred tax", "input tax",
          "output tax", "payment clearing", "operating income", "operating expense"}


def amount(v: Any) -> Decimal | None:
    """1,234.50 / '₹ 1,234.50' / '(1,234.50)' / '1234.5 Dr' -> Decimal; blanks and words -> None."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Q)
    s = str(v).strip()
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"(?i)\b(dr|cr)\.?$", "", s)
    s = re.sub(r"[^\d.\-]", "", s)
    if not s or s in ("-", ".", "-."):
        return None
    try:
        d = Decimal(s).quantize(Q)
    except InvalidOperation:
        return None
    return -d if neg else d


def _row(name, code=None, zoho_id=None, typ=None, group=None, debit=Decimal(0), credit=Decimal(0)) -> dict:
    net = Decimal(debit or 0) - Decimal(credit or 0)
    return {"name": str(name).strip(), "code": (str(code).strip() or None) if code else None, "zoho_id": str(zoho_id) if zoho_id else None,
            "type": typ or None, "group": group or None,
            "debit": str(max(net, Decimal(0)).quantize(Q)), "credit": str(max(-net, Decimal(0)).quantize(Q))}


# ---- the Excel / CSV export ------------------------------------------------------------------
HEAD_NAME = ("account", "account name", "particulars", "ledger", "ledger name", "name")
HEAD_CODE = ("account code", "code")
HEAD_DR = ("net debit", "closing debit", "debit", "debit balance", "dr", "closing balance debit", "debit (inr)", "net debit (inr)")
HEAD_CR = ("net credit", "closing credit", "credit", "credit balance", "cr", "closing balance credit", "credit (inr)", "net credit (inr)")
HEAD_BAL = ("closing balance", "net balance", "balance")


def _find(norm: list[str], names: tuple[str, ...]) -> int | None:
    for n in names:
        if n in norm:
            return norm.index(n)
    return None


def read_export(path: Path) -> tuple[list[dict], list[str], dict]:
    """-> rows, warnings, meta ({"title", "period_text"}) from Zoho's Trial Balance export (or any TB with debit/credit columns)."""
    rows = read_table(path)
    header_i = None
    for i, r in enumerate(rows[:40]):
        norm = [_norm(c) for c in r]
        if _find(norm, HEAD_NAME) is not None and (_find(norm, HEAD_DR) is not None or _find(norm, HEAD_BAL) is not None):
            header_i = i
            break
    if header_i is None:
        raise ProfileError("This doesn't look like a trial balance: it needs an 'Account' column and 'Debit' and 'Credit' "
                           "(or 'Net Debit' / 'Net Credit') columns. Export it from Zoho: Reports › Trial Balance › Export.")
    norm = [_norm(c) for c in rows[header_i]]
    # Zoho's export can repeat Debit/Credit for opening, period and closing: the last pair is the closing balance
    dr_all = [i for i, n in enumerate(norm) if n in HEAD_DR]
    cr_all = [i for i, n in enumerate(norm) if n in HEAD_CR]
    c_name, c_code = _find(norm, HEAD_NAME), _find(norm, HEAD_CODE)
    c_dr, c_cr = (dr_all[-1] if dr_all else None), (cr_all[-1] if cr_all else None)
    c_bal = _find(norm, HEAD_BAL) if c_dr is None else None
    meta = {"title": " ".join(str(c) for c in (rows[0] if rows else []) if c)[:200],
            "period_text": " ".join(" ".join(str(c) for c in r if c) for r in rows[:header_i])[:400]}
    out, warnings, seen = [], [], {}
    group = None
    for r in rows[header_i + 1:]:
        cell = lambda i: r[i] if i is not None and i < len(r) else None  # noqa: E731
        name = cell(c_name)
        if name is None or str(name).strip() == "":
            continue
        name = re.sub(r"\s+", " ", str(name)).strip()
        dr, cr = amount(cell(c_dr)), amount(cell(c_cr))
        if c_bal is not None:
            b = amount(cell(c_bal))
            raw = str(cell(c_bal) or "")
            if b is not None and re.search(r"(?i)cr\.?\s*$", raw):
                dr, cr = None, abs(b)
            elif b is not None:
                dr, cr = (b, None) if b >= 0 else (None, -b)
        if SKIP_NAME.match(name):
            continue
        if dr is None and cr is None:
            if _norm(name) in GROUPS or len(name) < 60:
                group = name
            continue
        if name in seen:
            warnings.append(f"'{name}' appears twice in the file; the two balances were added together")
            prev = out[seen[name]]
            net = Decimal(prev["debit"]) - Decimal(prev["credit"]) + (dr or 0) - (cr or 0)
            out[seen[name]] = _row(name, prev["code"], None, None, prev["group"], max(net, Decimal(0)), max(-net, Decimal(0)))
            continue
        seen[name] = len(out)
        out.append(_row(name, cell(c_code), None, None, group, dr or Decimal(0), cr or Decimal(0)))
    if not out:
        raise ProfileError("No ledger balances were found under the header row of this file.")
    return out, warnings, meta


# ---- the Zoho Trial Balance report (API) -------------------------------------------------------
_NAME_KEYS = ("account_name", "name", "account")
_ID_KEYS = ("account_id",)
_PAIRS = (("net_debit_total", "net_credit_total"), ("net_debit", "net_credit"), ("closing_debit", "closing_credit"), ("debit_total", "credit_total"),
          ("total_debit", "total_credit"), ("debit", "credit"), ("debit_amount", "credit_amount"))
_BAL_KEYS = ("net_balance", "closing_balance", "balance")


def _num(v) -> Decimal | None:
    if isinstance(v, dict):
        for k in ("value", "amount", "total"):
            if k in v:
                return amount(v[k])
        return None
    return amount(v)


def _is_account(d: dict) -> bool:
    has_name = any(isinstance(d.get(k), str) and d.get(k) for k in _NAME_KEYS)
    has_amt = any(a in d or b in d for a, b in _PAIRS) or any(k in d for k in _BAL_KEYS)
    return has_name and has_amt


def _children(d: dict) -> list[dict]:
    out = []
    for v in d.values():
        if isinstance(v, list):
            out.extend(x for x in v if isinstance(x, dict))
    return out


def read_report(data: dict) -> tuple[list[dict], list[str]]:
    """Leaf accounts in Zoho's trialbalance response, however deeply its groups nest. A dict with an account name and
    amounts is an account only if none of its children are accounts too (a group carries its total)."""
    found: list[dict] = []

    def walk(node, group=None, typ=None):
        if isinstance(node, list):
            for x in node:
                walk(x, group, typ)
            return
        if not isinstance(node, dict):
            return
        kids = _children(node)
        here_name = next((node.get(k) for k in _NAME_KEYS if isinstance(node.get(k), str) and node.get(k)), None)
        child_accounts = any(_is_account(k) or _children(k) for k in kids)
        if _is_account(node) and (node.get("account_id") or not child_accounts):
            # a real ledger (Zoho gives it an id); its sub-accounts, if any, are walked below as ledgers of their own
            found.append((node, group, typ))
            if not child_accounts:
                return
        for v in node.values():
            if isinstance(v, (list, dict)):
                walk(v, here_name or group, node.get("account_type") or typ)

    walk(data.get("trialbalance") or data.get("trial_balance") or data)
    rows, warnings, seen = [], [], {}
    for d, group, typ in found:
        name = next(str(d[k]).strip() for k in _NAME_KEYS if isinstance(d.get(k), str) and d.get(k))
        if SKIP_NAME.match(name):
            continue
        dr = cr = None
        for a, b in _PAIRS:
            if a in d or b in d:
                dr, cr = _num(d.get(a)), _num(d.get(b))
                break
        if dr is None and cr is None:
            bal = next((_num(d.get(k)) for k in _BAL_KEYS if k in d), None)
            if bal is None:
                continue
            dr, cr = (bal, None) if bal >= 0 else (None, -bal)
        zid = next((d.get(k) for k in _ID_KEYS if d.get(k)), None)
        key = str(zid or name)
        if key in seen:
            continue
        seen[key] = True
        rows.append(_row(name, d.get("account_code"), zid, d.get("account_type") or typ, group, dr or Decimal(0), cr or Decimal(0)))
    if not rows:
        warnings.append("Zoho's trial balance came back without any account balances")
    return rows, warnings


PL_TYPES = {"income", "other_income", "expense", "other_expense", "cost_of_goods_sold"}
PL_GROUPS = {"income", "other income", "expense", "expenses", "other expense", "other expenses", "cost of goods sold"}


def is_pl(row: dict, coa_type: str | None = None) -> bool:
    """An income or expense ledger: by the Chart of Accounts type, else Zoho's type or group heading."""
    t = (coa_type or row.get("type") or "").strip().lower().replace(" ", "_")
    if t:
        return t in PL_TYPES
    return (row.get("group") or "").strip().lower() in PL_GROUPS


def closing_tb(span: list[dict], year: list[dict], pl) -> tuple[list[dict], Decimal]:
    """Zoho's Trial Balance screen, rebuilt from two period reports: balance sheet ledgers from `span` (books start
    to year end, so closing balances), income and expense ledgers from `year` (this year only). Earlier years' profit
    (in `span`'s income and expenses but not in `year`'s) is folded into Retained Earnings, as Zoho does.
    `pl(row) -> bool` says whether a row is an income or expense ledger. Returns the rows and the earlier profit."""
    def net(rows):
        return sum((Decimal(r["debit"]) - Decimal(r["credit"]) for r in rows), Decimal(0))
    span_pl = [r for r in span if pl(r)]
    year_pl = [r for r in year if pl(r)]
    earlier_profit = -(net(span_pl) - net(year_pl))  # credit balance = profit
    out = [dict(r) for r in span if not pl(r)]
    re_row = next((r for r in out if name_key(r["name"]) == "retained earnings"), None)
    if earlier_profit:
        if re_row is None:
            re_row = _row("Retained Earnings", typ="equity", group="Equities")
            out.append(re_row)
        n = Decimal(re_row["debit"]) - Decimal(re_row["credit"]) - earlier_profit
        re_row.update(_row(re_row["name"], re_row.get("code"), re_row.get("zoho_id"), re_row.get("type"), re_row.get("group"),
                           max(n, Decimal(0)), max(-n, Decimal(0))))
    out.extend(dict(r) for r in year_pl)
    out = [r for r in out if Decimal(r["debit"]) or Decimal(r["credit"])]
    return out, earlier_profit


def add_opening(rows: list[dict], opening: list[dict]) -> None:
    """Puts each balance sheet ledger's balance at the start of the year (debit positive) on its row as "opening"."""
    by = {}
    for r in opening:
        by[r.get("zoho_id") or name_key(r["name"])] = Decimal(r["debit"]) - Decimal(r["credit"])
        by[name_key(r["name"])] = by[r.get("zoho_id") or name_key(r["name"])]
    for r in rows:
        v = by.get(r.get("zoho_id") or "") if r.get("zoho_id") else None
        if v is None:
            v = by.get(name_key(r["name"]))
        if v is not None:
            r["opening"] = str(v.quantize(Q))
    # ledgers with a balance at the start of the year but none at the end (sold, scrapped) still matter for the movement
    have = {name_key(r["name"]) for r in rows}
    for o in opening:
        if name_key(o["name"]) not in have and (Decimal(o["debit"]) or Decimal(o["credit"])):
            rows.append({**_row(o["name"], o.get("code"), o.get("zoho_id"), o.get("type"), o.get("group")),
                         "opening": str((Decimal(o["debit"]) - Decimal(o["credit"])).quantize(Q))})


def totals(rows: list[dict]) -> dict:
    dr = sum((Decimal(r["debit"]) for r in rows), Decimal(0))
    cr = sum((Decimal(r["credit"]) for r in rows), Decimal(0))
    return {"debit": str(dr), "credit": str(cr), "difference": str(dr - cr), "ledgers": len(rows)}


def name_key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "")).strip().lower()
