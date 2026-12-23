"""Tally's XML interface: the requests the app sends and how the answers are read.

Uses only Tally's classic "Export / Collection" request with inline TDL, which every Tally.ERP 9
and TallyPrime release answers the same way, so one set of requests serves all versions.
The connector posts these to Tally's HTTP port unchanged and hands back the raw bytes.
"""

import base64
import re
from xml.sax.saxutils import escape

from defusedxml import ElementTree as ET


def _collection(name: str, type_: str, methods: list[str], company: str | None = None, compute: dict[str, str] | None = None) -> str:
    sv = "<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
    if company:
        sv += f"<SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY>"
    body = "".join(f"<NATIVEMETHOD>{m}</NATIVEMETHOD>" for m in methods)
    body += "".join(f"<COMPUTE>{k}:{v}</COMPUTE>" for k, v in (compute or {}).items())
    return (
        "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST><TYPE>Collection</TYPE>"
        f"<ID>{name}</ID></HEADER><BODY><DESC><STATICVARIABLES>{sv}</STATICVARIABLES><TDL><TDLMESSAGE>"
        f'<COLLECTION NAME="{name}" ISMODIFY="No"><TYPE>{type_}</TYPE>{body}</COLLECTION>'
        "</TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>"
    )


def companies_request() -> str:
    """The companies open (loaded) in Tally right now."""
    return _collection("MA Companies", "Company", ["Name", "GUID", "BooksFrom", "StartingFrom"])


def groups_request(company: str) -> str:
    return _collection("MA Groups", "Group", ["Name", "GUID", "Parent"], company)


def ledgers_request(company: str) -> str:
    """Party GST details sit on the ledger itself in Tally.ERP 9 and TallyPrime before 3.0 (PartyGSTIN,
    GSTRegistrationType, LedStateName), and in dated sub-lists from TallyPrime 3.0 (LedGSTRegDetails,
    LedMailingDetails). Both are asked for; a release that doesn't know a field just leaves it out."""
    return _collection("MA Ledgers", "Ledger",
                       ["Name", "GUID", "Parent", "OpeningBalance", "ClosingBalance", "IsDeleted",
                        "PartyGSTIN", "GSTRegistrationType", "LedStateName", "IncomeTaxNumber",
                        "LedGSTRegDetails", "LedMailingDetails"],
                       company, {"MAPrimary": "$_PrimaryGroup"})


# ---- reading answers ---------------------------------------------------------------------
_BAD_REFS = re.compile(r"&#(?:x0*[0-8bcef]|x0*1[0-9a-f]|0*[0-8]|0*1[1-2]|0*1[4-9]|0*2[0-9]|0*3[01]);", re.I)
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def decode(body_b64: str) -> str:
    """Tally answers in UTF-8, or UTF-16 on some older setups; anything else is read as Latin-1 rather than failing."""
    raw = base64.b64decode(body_b64 or "")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    elif raw[:3] == b"\xef\xbb\xbf":
        text = raw[3:].decode("utf-8", errors="replace")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-16") if raw[1:2] == b"\x00" else raw.decode("latin-1")
    return text


def parse(text: str):
    """Tally puts characters such as &#4; (its 'Primary' marker) in names, which XML forbids: drop them first."""
    text = _CTRL.sub("", _BAD_REFS.sub("", text))
    text = re.sub(r"^<\?xml[^>]*\?>", "", text.strip())
    return ET.fromstring(text)


class TallyError(Exception):
    pass


def check(root) -> None:
    """Tally reports a problem (no such company, company not open) in LINEERROR or an empty DATA with an error line."""
    err = root.find(".//LINEERROR")
    if err is not None and (err.text or "").strip():
        raise TallyError(err.text.strip())


def _text(el, tag: str) -> str:
    c = el.find(tag)
    if c is None:
        c = el.find(f"{tag}.LIST/{tag}")
    return (c.text or "").strip() if c is not None and c.text else ""


def _objects(root, tag: str) -> list[dict]:
    out = []
    for el in root.iter(tag):
        name = (el.get("NAME") or _text(el, "NAME")).strip()
        if not name:
            continue
        row = {"name": name}
        for c in el:
            if c.tag not in ("NAME", "NAME.LIST") and len(c) == 0:
                row[c.tag.lower()] = (c.text or "").strip()
        out.append(row)
    return out


def _amount(v: str) -> float | None:
    """Tally amounts: '-1234.50' (debit) / '1234.50' (credit), sometimes with ' Dr'/' Cr' or currency text."""
    if not v:
        return None
    m = re.search(r"-?[\d,]+(?:\.\d+)?", v)
    if not m:
        return None
    n = float(m.group(0).replace(",", ""))
    if re.search(r"\bDr\b", v):
        n = -abs(n)
    elif re.search(r"\bCr\b", v):
        n = abs(n)
    return n


def _date(v: str) -> str | None:
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", (v or "").strip())
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def read_companies(root) -> list[dict]:
    return [{"name": r["name"], "guid": r.get("guid") or None, "books_from": _date(r.get("booksfrom", "")),
             "starting_from": _date(r.get("startingfrom", ""))} for r in _objects(root, "COMPANY")]


def _primary_marker(p: str) -> bool:
    return not p or p.strip().lower() in ("primary", "\x04 primary", "&#4; primary")


def read_groups(root) -> dict[str, str]:
    """Group name -> its top (primary) group, walking up the parents."""
    parent = {r["name"]: ("" if _primary_marker(r.get("parent", "")) else r.get("parent", "")) for r in _objects(root, "GROUP")}
    out = {}
    for g in parent:
        seen, cur = set(), g
        while parent.get(cur) and cur not in seen:
            seen.add(cur)
            cur = parent[cur]
        out[g] = cur
    return out


_GSTIN = re.compile(r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]{3}$")


def _latest(el, list_tag: str) -> dict:
    """The entry of a dated sub-list (LEDGSTREGDETAILS.LIST, LEDMAILINGDETAILS.LIST) in force last."""
    best, best_from = {}, ""
    for item in el.iter(list_tag):
        row = {c.tag.lower(): (c.text or "").strip() for c in item if len(c) == 0}
        f = row.get("applicablefrom", "")
        if not best or f >= best_from:
            best, best_from = row, f
    return best


def read_ledgers(root) -> list[dict]:
    out = []
    for el in root.iter("LEDGER"):
        name = (el.get("NAME") or _text(el, "NAME")).strip()
        if not name:
            continue
        r = {c.tag.lower(): (c.text or "").strip() for c in el if len(c) == 0}
        if r.get("isdeleted", "").lower() == "yes":
            continue
        reg, mail = _latest(el, "LEDGSTREGDETAILS.LIST"), _latest(el, "LEDMAILINGDETAILS.LIST")
        gstin = (reg.get("gstin") or r.get("partygstin") or "").replace(" ", "").upper()
        out.append({"name": name, "guid": r.get("guid") or None, "parent": r.get("parent") or None,
                    "primary": r.get("maprimary") or None, "gstin": gstin if _GSTIN.match(gstin) else None,
                    "gst_type": reg.get("gstregistrationtype") or r.get("gstregistrationtype") or None,
                    "state": reg.get("state") or reg.get("placeofsupply") or mail.get("state") or r.get("ledstatename") or None,
                    "pan": (r.get("incometaxnumber") or "").upper() or None,
                    "opening": _amount(r.get("openingbalance", "")), "closing": _amount(r.get("closingbalance", ""))})
    return out


# Tally's reserved top groups -> the account types the app uses (named as in Zoho's chart of accounts)
PRIMARY_TYPE = {
    "bank accounts": "Bank", "bank od a/c": "Bank", "bank occ a/c": "Bank", "cash-in-hand": "Cash",
    "sundry debtors": "Accounts Receivable", "sundry creditors": "Accounts Payable",
    "duties & taxes": "Other Current Liability", "current liabilities": "Other Current Liability", "provisions": "Other Current Liability",
    "suspense a/c": "Other Current Liability", "current assets": "Other Current Asset", "deposits (asset)": "Other Current Asset",
    "loans & advances (asset)": "Other Current Asset", "stock-in-hand": "Stock", "branch / divisions": "Other Current Asset",
    "fixed assets": "Fixed Asset", "investments": "Other Asset", "misc. expenses (asset)": "Other Asset",
    "capital account": "Equity", "reserves & surplus": "Equity",
    "loans (liability)": "Long Term Liability", "secured loans": "Long Term Liability", "unsecured loans": "Long Term Liability",
    "purchase accounts": "Cost Of Goods Sold", "direct expenses": "Cost Of Goods Sold", "indirect expenses": "Expense",
    "sales accounts": "Income", "direct incomes": "Income", "indirect incomes": "Other Income",
}
