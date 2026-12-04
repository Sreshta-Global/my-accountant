"""The reconciliation as an Excel workbook (matched, to review, unmatched on each side, invoices), and reading
it back once the user has typed in the "Match to" column of the unmatched sheets."""

from __future__ import annotations

import io
import re
from collections import defaultdict
from decimal import Decimal

import openpyxl
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Match, Record, RecoSession, RecoStatement

UNMATCHED_STATEMENT = "Statement not matched"
UNMATCHED_BILLING = "Billing not matched"
MATCH_TO = "Match to"
LINE_ID = "Line ID"
_HEAD = PatternFill("solid", fgColor="1F4E79")
_FILL = PatternFill("solid", fgColor="FFF2CC")
_MODE_TEXT = {"accepted": "matched", "recorded": "recorded", "proposed": "to review", "unmatched": "not found",
              "to_record": "to record", "no_statement": "no statement", "skipped": "already paid"}


def _n(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _sheet(wb, title: str, cols: list[str], rows: list[list], fill_col: str | None = None, note: str | None = None):
    ws = wb.create_sheet(title)
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = _HEAD
    for r in rows:
        ws.append(r)
    for i, c in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(12, min(45, len(c) + 6))
    if fill_col:
        k = cols.index(fill_col) + 1
        ws.cell(1, k).fill = PatternFill("solid", fgColor="BF8F00")
        for r in range(2, len(rows) + 2):
            ws.cell(r, k).fill = _FILL
    if note:
        ws.cell(1, len(cols) + 2, note).font = Font(italic=True, color="7F7F7F")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions if rows else None
    return ws


def _refs(recs: list[dict], key: str) -> str:
    return ", ".join(dict.fromkeys(str(r.get(key) or "") for r in recs if r.get(key)))


def _sum(recs: list[dict]) -> float:
    return float(sum((Decimal(r["amount"]) for r in recs), Decimal(0)))


def build(rv: dict) -> bytes:
    """rv: the review screen's data (api.reco.review)."""
    s = rv["session"]
    files = {st["id"]: st["file"] for st in s["statements"]}
    wb = openpyxl.Workbook()
    about = wb.active
    about.title = "About"
    for row in (("Reconciliation", s["name"]), ("Reconciliation ID", s["id"]), ("Company", s.get("org_name")),
                ("Billing sheet", s["files"]["left"]), ("Statements", s["files"]["right"]), ("", ""),
                ("How to pair the lines still unmatched", ""),
                ("1.", f"On '{UNMATCHED_STATEMENT}', type in '{MATCH_TO}' the invoice number(s) the statement line pays, separated by commas."),
                ("2.", f"Or on '{UNMATCHED_BILLING}', type in '{MATCH_TO}' the UTR / reference of the statement line(s) that paid it."),
                ("3.", "Keep the Line ID column and the sheet names as they are, and upload this file on the Unmatched tab."),
                ("4.", "You see every pair with its difference before anything is accepted.")):
        about.append(list(row))
    about["A1"].font = about["A7"].font = Font(bold=True)
    about.column_dimensions["A"].width, about.column_dimensions["B"].width = 34, 110

    inv_cols = ["Invoice", "Zoho invoice", "Customer", "Date", "Month sheet", "Invoice value", "Collected", "Status", "Modes"]
    _sheet(wb, "Invoices", inv_cols, [[
        i["reference"] or i["key"], i["target_reference"] if i["target_reference"] != i["reference"] else "", i["customer"], i["date"], i["sheet"],
        _n(i["total"] or i["legs_total"]), _n(i["legs_total"]), "done" if i["done"] else "open",
        "; ".join(f"{m['mode']} {m['amount']} {_MODE_TEXT.get(m['status'], m['status'])}" for m in i["modes"])] for i in rv["invoices"]])

    def match_rows(ms: list[dict], review: bool) -> list[list]:
        out = []
        for m in ms:
            L, R = m["left"], m["right"]
            row = [m["id"], "recorded" if m["kind"] == "recorded" else m["status"], m["kind"], _refs(L, "reference"), _refs(L, "target_reference"),
                   _refs(L, "counterparty"), _refs(L, "mode"), _sum(L), _sum(R) if R else None, float(Decimal(m["difference"])) if R else None,
                   _refs(R, "date"), _refs(R, "reference") or _refs(R, "payment_ref"), files.get(R[0]["statement_id"]) if R else "",
                   m.get("deposit_to") or "", m["reason"], m.get("note") or ""]
            if review:
                row[1:1] = [m["score"], m["confidence"]]
            else:
                row.append("in Zoho" if m.get("posted") else "on a Zoho sheet" if m.get("exported") else "")
            out.append(row)
        return out

    base = ["Match ID", "Status", "Kind", "Invoice", "Zoho invoice", "Customer", "Mode", "Billing amount", "Statement amount", "Difference",
            "Statement date", "Statement reference", "Statement file", "Deposit To", "Why", "Note"]
    acc = [m for m in rv["matches"] if m["status"] == "accepted"] + rv["recorded"]
    _sheet(wb, "Matched", base + ["Zoho"], match_rows(acc, False))
    _sheet(wb, "To review", base[:1] + ["Score", "Confidence"] + base[1:], match_rows([m for m in rv["matches"] if m["status"] == "proposed"], True))

    _sheet(wb, UNMATCHED_STATEMENT, [LINE_ID, "Statement file", "Date", "Amount", "Reference", "Payment reference", "Counterparty", "Description", MATCH_TO],
           [[r["id"], files.get(r["statement_id"]), r["date"], _n(r["amount"]), r["reference"], r["payment_ref"], r["counterparty"],
             r["description"], ""] for r in rv["unmatched_right"]],
           fill_col=MATCH_TO, note="Type the invoice number(s) this line pays")
    _sheet(wb, UNMATCHED_BILLING, [LINE_ID, "Month sheet", "Date", "Invoice", "Zoho invoice", "Customer", "Mode", "Amount", "Note", MATCH_TO],
           [[r["id"], r["sheet"], r["date"], r["reference"], r["target_reference"] if r["target_reference"] != r["reference"] else "",
             r["target_customer"] or r["counterparty"], r["mode"], _n(r["amount"]), r["target_note"] or "", ""] for r in rv["unmatched_left"]],
           fill_col=MATCH_TO, note="Type the UTR / reference of the statement line(s) that paid it")
    if rv["to_record"] or rv["recorded"]:
        _sheet(wb, "Cash to record", [LINE_ID, "Month sheet", "Date", "Invoice", "Customer", "Mode", "Amount"],
               [[r["id"], r["sheet"], r["date"], r["reference"], r["target_customer"] or r["counterparty"], r["mode"], _n(r["amount"])]
                for r in rv["to_record"]])
    if rv["excluded_left"]:
        _sheet(wb, "Skipped", [LINE_ID, "Date", "Invoice", "Customer", "Mode", "Amount", "Why"],
               [[r["id"], r["date"], r["reference"], r["counterparty"], r["mode"], _n(r["amount"]), r["excluded_reason"]] for r in rv["excluded_left"]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- reading it back ------------------------------------------------------------------
def read_filled(data: bytes, session_id: int) -> dict[str, list[tuple[int, str, int, tuple]]]:
    """{'R': [(line id, match to, excel row, (date, amount, reference))], 'L': [...]} for every row whose Match to is filled in.
    The date, amount and reference find the line again when matching ran again since the download (ids change)."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise ValueError("This is not an Excel workbook downloaded from this reconciliation") from e
    if "About" in wb.sheetnames:
        for row in wb["About"].iter_rows(max_row=10, values_only=True):
            if row and row[0] == "Reconciliation ID" and row[1] not in (None, "") and str(row[1]).strip() != str(session_id):
                raise ValueError(f"This workbook is from reconciliation {row[1]}, not this one ({session_id})")
    out: dict[str, list] = {"R": [], "L": []}
    found = False
    for title, side in ((UNMATCHED_STATEMENT, "R"), (UNMATCHED_BILLING, "L")):
        if title not in wb.sheetnames:
            continue
        found = True
        it = wb[title].iter_rows(values_only=True)
        head = [str(c or "").strip() for c in next(it, [])]
        if LINE_ID not in head or MATCH_TO not in head:
            raise ValueError(f"The '{title}' sheet needs its '{LINE_ID}' and '{MATCH_TO}' columns")
        ki, km = head.index(LINE_ID), head.index(MATCH_TO)
        ref_col = "Reference" if side == "R" else "Invoice"
        kd, ka, kr = (head.index(x) if x in head else None for x in ("Date", "Amount", ref_col))
        for n, row in enumerate(it, start=2):
            if not row or km >= len(row):
                continue
            val = str(row[km] or "").strip()
            if not val:
                continue
            try:
                lid = int(float(row[ki]))
            except (TypeError, ValueError):
                continue
            get = lambda k: row[k] if k is not None and k < len(row) else None  # noqa: E731
            amt = get(ka)
            out[side].append((lid, val, n, (str(get(kd) or "")[:10], Decimal(str(amt)).quantize(Decimal("0.01")) if amt not in (None, "") else None,
                                            _k(str(get(kr) or "")))))
    if not found:
        raise ValueError(f"No '{UNMATCHED_STATEMENT}' or '{UNMATCHED_BILLING}' sheet in this workbook")
    return out


def _k(v: str | None) -> str:
    return "".join(ch for ch in (v or "").upper() if ch.isalnum())


def _tokens(v: str) -> list[str]:
    return [t for t in (x.strip() for x in re.split(r"[,;\s]+", v)) if t]


def pairs(db: Session, s: RecoSession, filled: dict[str, list[tuple[int, str, int]]]) -> dict:
    """Turn each filled-in row into links between lines, join links that share a line, and check each pair."""
    recs = {r.id: r for r in db.scalars(select(Record).where(Record.session_id == s.id))}
    stmts = {st.id: st for st in db.scalars(select(RecoStatement).where(RecoStatement.session_id == s.id))}
    status: dict[int, str] = {}
    for m in db.scalars(select(Match).where(Match.session_id == s.id, Match.status != "rejected")):
        for i in m.items:
            status[i.record_id] = "recorded" if m.kind == "recorded" else m.status
    free = lambda r: status.get(r.id) in (None, "proposed")  # noqa: E731
    by_inv: dict[str, list[Record]] = defaultdict(list)
    by_ref: dict[str, list[Record]] = defaultdict(list)
    for r in recs.values():
        if r.side == "L" and not r.excluded_reason:
            for v in {r.invoice_key, r.reference, r.target_reference}:
                if v:
                    by_inv[_k(v)].append(r)
        elif r.side == "R":
            for v in {r.reference, r.payment_ref}:
                if v:
                    by_ref[_k(v)].append(r)

    def modes_ok(st: RecoStatement | None, leg: Record) -> bool:
        return not st or not st.modes or (leg.mode or "").lower() in {m.lower() for m in st.modes}

    def find_again(side: str, rid: int, ident: tuple) -> Record | None:
        """The line by its id, else (matching ran again since the download) by its date, amount and reference."""
        r = recs.get(rid)
        if r is not None and r.side == side:
            return r
        d, amt, ref = ident
        cand = [x for x in recs.values() if x.side == side and amt is not None and x.amount == amt and (x.date.isoformat() if x.date else "") == d
                and _k(x.reference) == ref]
        return cand[0] if len(cand) == 1 else None

    problems: list[dict] = []
    edges: list[tuple[int, int]] = []
    for rid, text, row, ident in filled["R"]:
        r = find_again("R", rid, ident)
        if not r or r.side != "R":
            problems.append({"sheet": UNMATCHED_STATEMENT, "row": row, "message": f"line {rid} is no longer in this reconciliation"})
            continue
        if not free(r):
            problems.append({"sheet": UNMATCHED_STATEMENT, "row": row, "message": f"Line {rid} is already {status[r.id]}"})
            continue
        st = stmts.get(r.statement_id)
        for tok in _tokens(text):
            legs = [l for l in by_inv.get(_k(tok), []) if free(l) and modes_ok(st, l)]
            if not legs:
                others = [l for l in by_inv.get(_k(tok), []) if free(l)]
                why = (f"invoice {tok} has no {' / '.join(st.modes)} amount left to match" if others and st and st.modes
                       else f"invoice {tok} is already matched" if by_inv.get(_k(tok)) else f"no invoice {tok} in the billing sheet")
                problems.append({"sheet": UNMATCHED_STATEMENT, "row": row, "message": why})
            edges.extend((l.id, r.id) for l in legs)
    for lid, text, row, ident in filled["L"]:
        leg = find_again("L", lid, ident)
        if not leg or leg.side != "L":
            problems.append({"sheet": UNMATCHED_BILLING, "row": row, "message": f"line {lid} is no longer in this reconciliation"})
            continue
        if not free(leg):
            problems.append({"sheet": UNMATCHED_BILLING, "row": row, "message": f"{leg.reference or 'Line ' + str(lid)} is already {status[leg.id]}"})
            continue
        for tok in _tokens(text):
            rs = [r for r in by_ref.get(_k(tok), []) if free(r) and modes_ok(stmts.get(r.statement_id), leg)]
            if not rs:
                problems.append({"sheet": UNMATCHED_BILLING, "row": row,
                                 "message": f"no free statement line with reference {tok}" + (f" for {leg.mode}" if by_ref.get(_k(tok)) else "")})
            edges.extend((leg.id, r.id) for r in rs)

    # Lines linked to each other, directly or through another line, form one pair (a split or a combined payment).
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        parent[find(a)] = find(b)
    groups: dict[int, set[int]] = defaultdict(set)
    for a, b in edges:
        groups[find(a)].update((a, b))
    out = []
    for ids in groups.values():
        L = sorted(i for i in ids if recs[i].side == "L")
        R = sorted(i for i in ids if recs[i].side == "R")
        lsum = sum((recs[i].amount for i in L), Decimal(0))
        rsum = sum((recs[i].amount for i in R), Decimal(0))
        sts = {recs[i].statement_id for i in R}
        issue = "Statement lines from different statements; pair them separately" if len(sts) > 1 else None
        out.append({
            "left_ids": L, "right_ids": R, "difference": str(rsum - lsum), "problem": issue,
            "replaces_proposal": any(status.get(i) == "proposed" for i in ids),
            "left": [{"id": i, "reference": recs[i].reference, "customer": recs[i].target_customer or recs[i].counterparty, "mode": recs[i].mode,
                      "amount": str(recs[i].amount), "date": recs[i].date.isoformat() if recs[i].date else None} for i in L],
            "right": [{"id": i, "reference": recs[i].reference or recs[i].payment_ref, "counterparty": recs[i].counterparty,
                       "amount": str(recs[i].amount), "date": recs[i].date.isoformat() if recs[i].date else None} for i in R],
        })
    out.sort(key=lambda p: (p["problem"] is not None, abs(Decimal(p["difference"])), p["left_ids"][:1]))
    return {"pairs": out, "problems": problems, "rows": len(filled["R"]) + len(filled["L"])}
