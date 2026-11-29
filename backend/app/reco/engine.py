"""Source-agnostic reconciliation engine.

Matches a LEFT list (things that should be settled, e.g. invoice payment legs)
against a RIGHT list (money that arrived, e.g. Paytm or bank lines). Both sides
are already in the common schema, so the engine knows nothing about Paytm,
Zoho or any particular file. Everything that varies between clients lives in
the rule set (plain data, saved per client and source pair).

Passes run in order and each only sees records still unmatched:

  1. reference   exact amount and the left reference appears on the right line
  2. exact       exact amount, date offset inside the normal window (e.g. T+0..T+2, preferring T+1)
  3. near        amount within tolerance, inside the normal window
  4. split       2..N right lines that add up exactly to one left line
  5. combined    one right line that equals 2..N left lines of the same date
  6. late        exact amount, date offset outside the normal window but inside the extended one

Every result carries a 0-100 score, a confidence band and a human-readable reason.
Nothing here is final: results are proposals that a user accepts or rejects.
"""

from __future__ import annotations

import bisect
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import combinations

from rapidfuzz import fuzz

DEFAULT_RULES: dict = {
    "left_label": "Invoice leg",
    "right_label": "Receipt",
    "left_modes": None,  # e.g. ["UPI TBDS", "Card"]; None = all
    "date_offset": {"preferred": 1, "min": 0, "max": 2, "extended_min": -1, "extended_max": 5},
    "reference_match": {"enabled": True, "min_length": 4},
    "amount_tolerance": {"abs": 15, "pct": 0.0},
    "splits": {"enabled": True, "max_parts": 3, "max_spread_days": 1},
    "combined": {"enabled": True, "max_parts": 2},
    "name_match": {"enabled": True, "strong": 80, "weak": 35},
    # A right line whose counterparty matches the pattern was paid in that mode.
    "mode_hints": {},
    "confidence": {"high": 90, "medium": 70},
}

HONORIFICS = re.compile(r"\b(mr|mrs|ms|miss|dr|m/s|ms\.|mr\.|mrs\.|shri|smt|sri)\b\.?", re.I)


def merge_rules(overrides: dict | None) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_RULES.items()}
    for k, v in (overrides or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


@dataclass
class Rec:
    id: int
    date: date | None
    amount: Decimal
    counterparty: str | None = None
    reference: str | None = None
    description: str | None = None
    mode: str | None = None
    payment_ref: str | None = None  # UPI transaction ID / UTR, or card last digits, recorded on the left side


@dataclass
class MatchResult:
    kind: str  # one_to_one | split | combined
    pass_name: str
    score: int
    confidence: str
    reason: str
    left_ids: list[int]
    right_ids: list[int]
    difference: Decimal = Decimal(0)  # sum(right) - sum(left)


@dataclass
class EngineResult:
    matches: list[MatchResult] = field(default_factory=list)
    unmatched_left: list[int] = field(default_factory=list)
    unmatched_right: list[int] = field(default_factory=list)
    skipped_left: list[int] = field(default_factory=list)


def norm_name(s: str | None) -> str:
    if not s:
        return ""
    s = HONORIFICS.sub(" ", s)
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().upper()


def is_informative_name(s: str) -> bool:
    """Masked card numbers, 'DEBIT_CARD' etc. carry no name information."""
    return bool(s) and bool(re.search(r"[A-Z]{3,}", s)) and s not in ("DEBIT CARD", "CREDIT CARD", "GENERAL CUSTOMER")


def name_similarity(a: str | None, b: str | None) -> int | None:
    na, nb = norm_name(a), norm_name(b)
    if not (is_informative_name(na) and is_informative_name(nb)):
        return None
    score = max(fuzz.token_set_ratio(na, nb), fuzz.partial_ratio(na.split()[0], nb) if na.split() else 0)
    # First names often match while surnames are initials ("SUJITH S M" vs "SUJITH MENON").
    fa, fb = na.split()[0], nb.split()[0]
    if len(fa) >= 3 and (fa == fb or fa.startswith(fb) or fb.startswith(fa)):
        score = max(score, 85)
    return int(score)


def _norm_ref(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


class Engine:
    def __init__(self, rules: dict | None = None):
        self.r = merge_rules(rules)
        self.mode_hints = {m: re.compile(p, re.I) for m, p in (self.r.get("mode_hints") or {}).items()}

    # ---- helpers -------------------------------------------------------
    def _offset(self, left: Rec, right: Rec) -> int | None:
        if left.date is None or right.date is None:
            return None
        return (right.date - left.date).days

    def _in_window(self, off: int | None, extended: bool = False) -> bool:
        d = self.r["date_offset"]
        if off is None:
            return False
        lo, hi = (d["extended_min"], d["extended_max"]) if extended else (d["min"], d["max"])
        return lo <= off <= hi

    def _tolerance(self, amount: Decimal) -> Decimal:
        t = self.r["amount_tolerance"]
        return max(Decimal(str(t.get("abs", 0))), abs(amount) * Decimal(str(t.get("pct", 0))) / 100)

    def _soft_signals(self, left: Rec, rights: list[Rec]) -> tuple[int, list[str]]:
        """Name and payment-mode hints: a few points up or down, plus reasons."""
        adj, why = 0, []
        nm = self.r["name_match"]
        if nm.get("enabled"):
            sims = [s for s in (name_similarity(left.counterparty, r.counterparty) for r in rights) if s is not None]
            if sims:
                best = max(sims)
                if best >= nm["strong"]:
                    adj += 4
                    why.append(f"name matches ({best}%)")
                elif best < nm["weak"]:
                    adj -= 6
                    why.append(f"name differs ({best}%)")
        for mode, rx in self.mode_hints.items():
            hinted = [r for r in rights if r.counterparty and rx.search(r.counterparty)]
            if hinted:
                if (left.mode or "").lower() == mode.lower():
                    adj += 2
                    why.append(f"{mode.lower()} payer on a {mode.lower()} leg")
                else:
                    adj -= 4
                    why.append(f"{mode.lower()} payer but leg is {left.mode}")
        return adj, why

    def _offset_text(self, off: int | None) -> str:
        if off is None:
            return "no date"
        return f"T{off:+d}" if off else "T+0"

    def _band(self, score: int) -> str:
        c = self.r["confidence"]
        return "high" if score >= c["high"] else "medium" if score >= c["medium"] else "low"

    # ---- main ------------------------------------------------------------
    def run(self, lefts: list[Rec], rights: list[Rec]) -> EngineResult:
        res = EngineResult()
        modes = self.r.get("left_modes")
        if modes:
            allowed = {m.lower() for m in modes}
            res.skipped_left = [x.id for x in lefts if (x.mode or "").lower() not in allowed]
            lefts = [x for x in lefts if (x.mode or "").lower() in allowed]

        L = {x.id: x for x in lefts}
        R = {x.id: x for x in rights}
        free_l, free_r = set(L), set(R)

        def add(kind, pname, score, reason, lids, rids):
            score = max(1, min(100, int(score)))
            diff = sum((R[i].amount for i in rids), Decimal(0)) - sum((L[i].amount for i in lids), Decimal(0))
            res.matches.append(MatchResult(kind, pname, score, self._band(score), reason, list(lids), list(rids), diff))
            free_l.difference_update(lids)
            free_r.difference_update(rids)

        by_amount: dict[Decimal, list[int]] = defaultdict(list)
        for r in rights:
            by_amount[r.amount].append(r.id)

        # 1. reference: payment reference on the invoice side, or the invoice number on the receipt
        if self.r["reference_match"].get("enabled"):
            self._reference_pass(L, R, free_l, free_r, add, by_amount)

        # 2 + 3 + 6: one-to-one passes, resolved globally best-score-first.
        self._one_to_one(L, R, free_l, free_r, add, pass_name="exact", exact=True, extended=False)
        self._one_to_one(L, R, free_l, free_r, add, pass_name="near", exact=False, extended=False)

        # 4. split: several receipts -> one leg
        sp = self.r["splits"]
        if sp.get("enabled"):
            self._splits(L, R, free_l, free_r, add, sp)

        # 5. combined: one receipt -> several legs of the same date
        cb = self.r["combined"]
        if cb.get("enabled"):
            self._combined(L, R, free_l, free_r, add, cb)

        self._one_to_one(L, R, free_l, free_r, add, pass_name="late", exact=True, extended=True)

        res.unmatched_left = sorted(free_l)
        res.unmatched_right = sorted(free_r)
        return res

    def _reference_pass(self, L, R, free_l, free_r, add, by_amount):
        cfg = self.r["reference_match"]
        minlen = int(cfg.get("min_length", 6))
        card_n = int(cfg.get("card_digits", 4))
        by_ref: dict[str, list[int]] = defaultdict(list)
        by_card: dict[str, list[int]] = defaultdict(list)
        for r in R.values():
            if _norm_ref(r.reference):
                by_ref[_norm_ref(r.reference)].append(r.id)
            digits = _card_tail(r.counterparty) or _card_tail(r.reference)
            if digits:
                by_card[digits[-card_n:]].append(r.id)
        hay = {r.id: "|".join(_norm_ref(x) for x in (r.reference, r.description, r.counterparty)) for r in R.values()}

        cands = []  # (score, lid, rid, reason)
        for lid in free_l:
            left = L[lid]
            pr = _norm_ref(left.payment_ref)
            if pr and pr.isdigit() and len(pr) <= 6:  # card: last digits of the card number
                tail = pr[-card_n:]
                for rid in by_card.get(tail, []):
                    right = R[rid]
                    off = self._offset(left, right)
                    diff = right.amount - left.amount
                    if diff == 0 and self._in_window(off):
                        score, why = 96, f"Card ending {tail}, exact amount, {self._offset_text(off)}"
                    elif diff == 0 and self._in_window(off, extended=True):
                        score, why = 80, f"Card ending {tail}, exact amount, date gap {self._offset_text(off)}"
                    elif abs(diff) <= self._tolerance(left.amount) and self._in_window(off):
                        score, why = 72, f"Card ending {tail}, amount differs by Rs {diff:+,.2f}"
                    else:
                        continue  # the digits alone are too weak
                    cands.append((score, lid, rid, why))
            elif pr and len(pr) >= minlen:  # UPI transaction ID / UTR / RRN
                rids = set(by_ref.get(pr, []))
                if len(pr) >= 8:
                    rids |= {rid for rid, h in hay.items() if pr in h}
                for rid in rids:
                    diff = R[rid].amount - left.amount
                    if diff == 0:
                        cands.append((100, lid, rid, f"Payment reference {left.payment_ref} and amount match"))
                    else:
                        cands.append((78, lid, rid, f"Payment reference {left.payment_ref} matches, amount differs by Rs {diff:+,.2f}"))
            ref = _norm_ref(left.reference)
            if len(ref) >= minlen:  # invoice number written on the receipt
                for rid in by_amount.get(left.amount, []):
                    if ref in hay[rid]:
                        cands.append((99, lid, rid, f"Exact amount and invoice {left.reference} on the receipt"))

        count_l: dict[tuple, int] = defaultdict(int)
        count_r: dict[tuple, int] = defaultdict(int)
        for c in cands:
            count_l[(c[1], c[0])] += 1
            count_r[(c[2], c[0])] += 1
        for score, lid, rid, why in sorted(cands, key=lambda c: (-c[0], c[1], c[2])):
            if lid not in free_l or rid not in free_r:
                continue
            if count_l[(lid, score)] > 1 or count_r[(rid, score)] > 1:
                score, why = min(score, 72), why + "; more than one candidate, check"
            adj, signals = self._soft_signals(L[lid], [R[rid]])
            if adj < 0 and score > 72:
                why += "; " + ", ".join(signals)
            add("one_to_one", "reference", score, why, [lid], [rid])

    def _one_to_one(self, L, R, free_l, free_r, add, *, pass_name, exact, extended):
        pref = self.r["date_offset"]["preferred"]
        cands = []  # (score, -abs_diff, lid, rid, reason)
        free_r_list = [R[i] for i in free_r]
        by_amt: dict[Decimal, list[Rec]] = defaultdict(list)
        for r in free_r_list:
            by_amt[r.amount].append(r)
        sorted_r = sorted(free_r_list, key=lambda r: r.amount)

        amounts = [r.amount for r in sorted_r]
        for lid in free_l:
            left = L[lid]
            if exact:
                pool = by_amt.get(left.amount, [])
            else:
                tol = self._tolerance(left.amount)
                lo = bisect.bisect_left(amounts, left.amount - tol)
                hi = bisect.bisect_right(amounts, left.amount + tol)
                pool = [r for r in sorted_r[lo:hi] if r.amount != left.amount]
            for right in pool:
                off = self._offset(left, right)
                inside = self._in_window(off)
                if extended:
                    if inside or not self._in_window(off, extended=True):
                        continue
                elif not inside:
                    continue
                diff = right.amount - left.amount
                if pass_name == "exact":
                    score = 95 if off == pref else 85
                    reason = f"Exact amount, {self._offset_text(off)}"
                elif pass_name == "near":
                    rel = float(abs(diff)) / max(float(self._tolerance(left.amount)), 1.0)
                    score = 74 - int(rel * 14) - (0 if off == pref else 5)
                    reason = f"Amount differs by Rs {diff:+,.2f}, {self._offset_text(off)}"
                else:
                    score = 62
                    reason = f"Exact amount but date gap {self._offset_text(off)}"
                adj, why = self._soft_signals(left, [right])
                score += adj
                if why:
                    reason += "; " + ", ".join(why)
                cands.append((score, -abs((off or 0) - pref), -abs(diff), lid, right.id, reason))

        # Ambiguity: when one leg has several equally good receipts (or the reverse)
        # we still propose the best, but never as high confidence.
        top_l: dict[int, list[int]] = defaultdict(list)
        top_r: dict[int, list[int]] = defaultdict(list)
        for c in cands:
            top_l[c[3]].append(c[0])
            top_r[c[4]].append(c[0])

        cands.sort(key=lambda c: (c[0], c[1], c[2], -c[3], -c[4]), reverse=True)
        for score, _o, _d, lid, rid, reason in cands:
            if lid not in free_l or rid not in free_r:
                continue
            ties_l = sum(1 for s in top_l[lid] if s == score)
            ties_r = sum(1 for s in top_r[rid] if s == score)
            if ties_l > 1 or ties_r > 1:
                n = max(ties_l, ties_r)
                score = min(score, 72)
                reason += f"; {n} equally likely candidates, check"
            add("one_to_one", pass_name, score, reason, [lid], [rid])

    def _splits(self, L, R, free_l, free_r, add, sp):
        max_parts = int(sp.get("max_parts", 3))
        spread = int(sp.get("max_spread_days", 1))
        for lid in sorted(free_l, key=lambda i: (-L[i].amount, i)):
            left = L[lid]
            pool = [
                R[i] for i in free_r
                if 0 < R[i].amount < left.amount and self._in_window(self._offset(left, R[i]))
            ]
            if len(pool) < 2:
                continue
            pool.sort(key=lambda r: (r.date or date.min, r.id))
            found: list[tuple[Rec, ...]] = []
            for n in range(2, max_parts + 1):
                if n == 2:
                    seen: dict[Decimal, list[Rec]] = defaultdict(list)
                    for r in pool:
                        for o in seen.get(left.amount - r.amount, []):
                            found.append((o, r))
                        seen[r.amount].append(r)
                elif len(pool) <= 60:
                    found.extend(c for c in combinations(pool, n) if sum(x.amount for x in c) == left.amount)
                if found:
                    break
            found = [c for c in found if _spread(c) <= spread]
            if not found:
                continue

            def rank(c):
                adj, _ = self._soft_signals(left, list(c))
                return (adj, -_spread(c), -len(c))

            found.sort(key=rank, reverse=True)
            best = found[0]
            adj, why = self._soft_signals(left, list(best))
            score = 76 + adj - 3 * (len(best) - 2)
            reason = f"Split: {len(best)} receipts add up to the leg"
            if why:
                reason += "; " + ", ".join(why)
            if len(found) > 1:
                score = min(score, 66)
                reason += f"; {len(found)} possible combinations, check"
            add("split", "split", score, reason, [lid], [r.id for r in best])

    def _combined(self, L, R, free_l, free_r, add, cb):
        max_parts = int(cb.get("max_parts", 2))
        for rid in sorted(free_r, key=lambda i: (-R[i].amount, i)):
            right = R[rid]
            pool = [
                L[i] for i in free_l
                if 0 < L[i].amount < right.amount and self._in_window(self._offset(L[i], right))
            ]
            by_date: dict = defaultdict(list)
            for x in pool:
                by_date[x.date].append(x)
            found = []
            for _, group in by_date.items():
                if len(group) < 2 or len(group) > 40:
                    continue
                for n in range(2, max_parts + 1):
                    found.extend(c for c in combinations(group, n) if sum(x.amount for x in c) == right.amount)
            if not found:
                continue
            # Prefer legs of the same invoice (card + UPI on one bill) or the same customer.
            def rank(c):
                same_ref = len({x.reference for x in c}) == 1
                same_name = len({norm_name(x.counterparty) for x in c}) == 1
                return (same_ref, same_name, -len(c))

            found.sort(key=rank, reverse=True)
            best = found[0]
            same_ref = len({x.reference for x in best}) == 1
            score = 74 if same_ref else 64
            reason = f"Combined: 1 receipt equals {len(best)} legs" + (" of the same invoice" if same_ref else "")
            if len(found) > 1:
                score = min(score, 62)
                reason += f"; {len(found)} possible combinations, check"
            add("combined", "combined", score, reason, [x.id for x in best], [rid])


_CARD_TAIL = re.compile(r"[\*Xx]{4,}\s*-?\s*(\d{4,6})\s*$")


def _card_tail(s: str | None) -> str | None:
    """'************1260' -> '1260' (masked card numbers on settlement statements)."""
    m = _CARD_TAIL.search(s or "")
    return m.group(1) if m else None


def _spread(c) -> int:
    ds = [x.date for x in c if x.date]
    return (max(ds) - min(ds)).days if ds else 0
