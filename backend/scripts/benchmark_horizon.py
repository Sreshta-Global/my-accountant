"""Run the engine on the rebuilt Horizon TBDS data and compare with the manual workbook.

    python scripts/build_horizon_fixtures.py
    python scripts/benchmark_horizon.py [--month 10]
"""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.presets.horizon import PROFILES_HORIZON as PROFILES, RULE_SETS_HORIZON as RULE_SETS  # noqa: E402
from app.ingest.parser import parse_file  # noqa: E402
from app.reco.engine import Engine, Rec  # noqa: E402

FIX = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "horizon"


def profile(key):
    return next(p for p in PROFILES if p["key"] == key)["config"]


def run(month: int | None = None, verbose: bool = False) -> dict:
    left_rows = parse_file(FIX / "daily_billing.csv", profile("horizon_daily_billing"))
    right_rows = parse_file(FIX / "paytm_tbds.csv", profile("horizon_paytm"))
    if month:
        left_rows = [r for r in left_rows if r.date and r.date.month == month]
        right_rows = [r for r in right_rows if r.date and (r.date.month == month or (r.date.month == month + 1 and r.date.day <= 3))]
    lefts = [Rec(i, r.date, r.amount, r.counterparty, r.reference, r.description, r.mode) for i, r in enumerate(left_rows)]
    rights = [Rec(10_000 + i, r.date, r.amount, r.counterparty, r.reference, r.description, r.mode) for i, r in enumerate(right_rows)]
    rules = next(r for r in RULE_SETS if r["key"] == "horizon_paytm")["config"]
    res = Engine(rules).run(lefts, rights)

    # Manual answers keyed by (invoice, mode) -> set of receipt refs
    manual = {}
    with open(FIX / "manual_answers.csv") as f:
        for a in csv.DictReader(f):
            manual[(a["invoice"], {"UPI TBDS": "UPI"}.get(a["mode"], a["mode"]))] = (a["manual_status"], set(filter(None, (x.strip() for x in a["manual_receipts"].split(";")))))
    L = {x.id: x for x in lefts}
    R = {x.id: x for x in rights}
    rref = {x.id: right_rows[x.id - 10_000].reference for x in rights}

    engine_pairs = {}
    for m in res.matches:
        for lid in m.left_ids:
            engine_pairs[(L[lid].reference, L[lid].mode)] = ({rref[r] for r in m.right_ids}, m)

    stats = Counter()
    disagreements = []
    for key, (status, refs) in manual.items():
        if month and key not in {(x.reference, x.mode) for x in lefts}:
            continue
        manual_found = status != "Unidentified"
        eng = engine_pairs.get(key)
        stats["legs"] += 1
        stats["manual_found"] += manual_found
        stats["engine_found"] += bool(eng)
        if eng:
            stats[f"engine_{eng[1].confidence}"] += 1
        if manual_found and eng:
            if eng[0] == refs:
                stats["agree"] += 1
            else:
                stats["disagree"] += 1
                disagreements.append((key, refs, eng[0], eng[1].reason))
        elif manual_found and not eng:
            stats["manual_only"] += 1
            disagreements.append((key, refs, None, ""))
        elif eng and not manual_found:
            stats["engine_only"] += 1
    stats["unmatched_receipts"] = len(res.unmatched_right)
    stats["receipts"] = len(rights)
    if verbose:
        for d in disagreements[:40]:
            print("  ", d)
    return dict(stats)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", type=int)
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    print(run(a.month, a.v))
