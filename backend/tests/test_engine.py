from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.ingest.builtins import RULE_SETS
from app.reco.engine import Engine, Rec, name_similarity

D = date(2026, 10, 1)
RULES = next(r for r in RULE_SETS if r["key"] == "collections_vs_statement")["config"]
REF_RULES = next(r for r in RULE_SETS if r["key"] == "open_invoices_by_reference")["config"]


def L(i, amt, name="Mr. Ravi Kumar", mode="UPI", d=D, ref=None, pref=None):
    return Rec(i, d, Decimal(amt), name, ref or f"INV-{i}", None, mode, pref)


def R(i, amt, name="RAVI K", days=1, ref=None):
    return Rec(i, D + timedelta(days=days), Decimal(amt), name, ref, None, None)


def run(lefts, rights):
    return Engine(RULES).run(lefts, rights)


def test_exact_t_plus_1_is_high():
    res = run([L(1, 1000)], [R(101, 1000)])
    (m,) = res.matches
    assert (m.pass_name, m.confidence, m.left_ids, m.right_ids) == ("exact", "high", [1], [101])


def test_prefers_t_plus_1_and_name_over_other_days():
    res = run([L(1, 1000)], [R(101, 1000, "ANITA S", days=0), R(102, 1000, "RAVI K", days=1)])
    assert res.matches[0].right_ids == [102]
    assert res.unmatched_right == [101]


def test_near_amount_within_tolerance_is_a_suggestion():
    (m,) = run([L(1, 1087)], [R(101, 1086)]).matches
    assert m.pass_name == "near" and m.confidence != "high" and m.difference == Decimal(-1)


def test_split_receipts():
    (m,) = run([L(1, 174800, "Mr. Chethan", "Card")], [R(101, 140000, "************5361"), R(102, 34800, "************0012")]).matches
    assert m.kind == "split" and sorted(m.right_ids) == [101, 102]


def test_combined_receipt_for_two_legs_of_one_invoice():
    lefts = [L(1, 100000, ref="INV-9"), L(2, 16127, mode="Card", ref="INV-9")]
    (m,) = run(lefts, [R(101, 116127)]).matches
    assert m.kind == "combined" and sorted(m.left_ids) == [1, 2] and "same invoice" in m.reason


def test_ambiguous_same_amount_is_never_high():
    lefts = [L(1, 500, "General customer"), L(2, 500, "General customer")]
    rights = [R(101, 500, "X Y"), R(102, 500, "P Q")]
    res = run(lefts, rights)
    assert len(res.matches) == 2 and all(m.confidence != "high" for m in res.matches)


def test_other_modes_skipped():
    res = run([L(1, 1000, mode="Cash")], [R(101, 1000)])
    assert res.skipped_left == [1] and not res.matches


def test_card_hint_penalises_upi_leg():
    res = run([L(1, 2000, "Mr. Ravi", "UPI"), L(2, 2000, "Mr. Ravi", "Card")], [R(101, 2000, "************1234")])
    assert res.matches[0].left_ids == [2]


def test_upi_transaction_id_beats_amount_and_date():
    lefts = [L(1, 1500, "General customer", pref="432198765012")]
    rights = [R(101, 1500, "SOMEONE", days=1), R(102, 1500, "OTHER", days=3, ref="432198765012")]
    (m,) = Engine(REF_RULES).run(lefts, rights).matches
    assert m.right_ids == [102] and m.pass_name == "reference" and m.score == 100


def test_upi_reference_with_different_amount_is_medium():
    (m,) = Engine(REF_RULES).run([L(1, 1500, pref="432198765012")], [R(102, 1000, ref="432198765012")]).matches
    assert m.confidence == "medium" and m.difference == Decimal(-500)


def test_card_last_6_digits_match_masked_last_4():
    lefts = [L(1, 2500, "Mr. A", "Card", pref="601260"), L(2, 2500, "Mr. B", "Card", pref="604411")]
    rights = [R(101, 2500, "************4411"), R(102, 2500, "************1260")]
    res = Engine(REF_RULES).run(lefts, rights)
    pairs = {m.left_ids[0]: m.right_ids[0] for m in res.matches}
    assert pairs == {1: 102, 2: 101}
    assert all(m.pass_name == "reference" and m.confidence == "high" for m in res.matches)


def test_card_digits_alone_are_not_enough():
    res = Engine(REF_RULES).run([L(1, 2500, mode="Card", pref="601260")], [R(101, 9999, "************1260")])
    assert not res.matches


def test_name_similarity():
    assert name_similarity("Mr. Sujith Menon", "SUJITH S M") >= 80
    assert name_similarity("Mr. Abhishek Caleb", "ABHISHEK S C") >= 80
    assert name_similarity("Mr. Dhruv", "************1234") is None


FIX = Path(__file__).parent / "fixtures" / "horizon"


@pytest.mark.skipif(not (FIX / "manual_answers.csv").exists(), reason="run scripts/build_horizon_fixtures.py first")
def test_horizon_tbds_benchmark():
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from benchmark_horizon import run as bench

    s = bench()
    # Exit criterion: at least as many lines matched as the manual workbook, and nearly all the same pairs.
    assert s["engine_found"] >= s["manual_found"]
    assert s["agree"] / s["manual_found"] >= 0.99
