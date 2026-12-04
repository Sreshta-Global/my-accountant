"""One invoice, several payment modes: each statement settles only its own mode's column, each with its own
Deposit To; cash is recorded only when the user confirms; a receipt above the invoice leaves an advance."""

from decimal import Decimal

from tests.test_api import admin, c, deposit_accounts, horizon, ids, wait_ready  # noqa: F401 (fixtures)

BILLING = """Date,Invoice No,Customer Name,Invoice Amt,UPI,Card,Cash
01-11-2026,INV-D-21,Mr. Three Modes,3000,1000,1500,500
01-11-2026,INV-D-22,Ms. Upi Only,800,800,,
01-11-2026,INV-B-23,Mr. Other Outlet,600,600,,
01-11-2026,INV-D-24,Mr. Paid More,400,400,,
"""
UPI = """Settlement Date,Payer Name,Amount Received,Transaction ID
02-Nov-26,THREE MODES,1000,U1
02-Nov-26,UPI ONLY,800,U2
02-Nov-26,OTHER OUTLET,600,U3
02-Nov-26,PAID MORE,450,U4
"""
CARD = """Settlement Date,Payer Name,Amount Received,Transaction ID
02-Nov-26,************4421,1500,C1
"""


def _setup(c, admin, horizon):
    files = [("files", (n, d.encode(), "text/csv")) for n, d in
             (("billing nov.csv", BILLING), ("upi nov.csv", UPI), ("card settlement nov.csv", CARD))]
    ups = {u["filename"]: u["id"] for u in c.post(f"/api/clients/{horizon['id']}/uploads", headers=admin, files=files).json()}
    return ups


def test_detect_roles_and_modes(c, admin, horizon):
    ups = _setup(c, admin, horizon)
    d = {n: c.post(f"/api/clients/{horizon['id']}/uploads/{u}/detect", headers=admin).json() for n, u in ups.items()}
    assert d["billing nov.csv"]["role"] == "billing"
    assert d["upi nov.csv"]["role"] == "statement" and d["upi nov.csv"]["modes"] == ["UPI"]
    assert d["card settlement nov.csv"]["role"] == "statement" and d["card settlement nov.csv"]["modes"] == ["Card"]


def test_two_statements_one_invoice_each_mode(c, admin, horizon):
    ups = _setup(c, admin, horizon)
    profiles, rules = ids(c, admin, horizon["id"])
    org = horizon["orgs"][0]["id"]
    deps = deposit_accounts(c, admin, org)
    if "Cash on hand" not in deps:
        deps["Cash on hand"] = c.post(f"/api/admin/orgs/{org}/deposit-accounts", headers=admin, json={"name": "Cash on hand"}).json()["id"]
    tbds, ymsb, cash = deps["Paytm - TBDS"], deps["Paytm - YMS-B"], deps["Cash on hand"]
    # TBDS settles only the D series
    bad = c.patch(f"/api/admin/deposit-accounts/{tbds}", headers=admin, json={"invoice_ref_regex": "([unclosed"})
    assert bad.status_code == 400
    assert c.patch(f"/api/admin/deposit-accounts/{tbds}", headers=admin, json={"invoice_ref_regex": "^INV-D"}).status_code == 200
    try:
        body = {
            "name": "Nov modes", "org_id": org, "input_type": "A", "ruleset_id": rules["collections_vs_statement"],
            "left_upload_id": ups["billing nov.csv"], "left_profile_id": profiles["billing_sheet_modes"],
            "statements": [
                {"upload_id": ups["upi nov.csv"], "profile_id": profiles["payment_statement"], "modes": ["UPI"], "deposit_account_id": tbds},
                {"upload_id": ups["card settlement nov.csv"], "profile_id": profiles["payment_statement"], "modes": ["Card"], "deposit_account_id": ymsb},
            ],
        }
        r = c.post(f"/api/clients/{horizon['id']}/reco-sessions", headers=admin, json=body)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        s = wait_ready(c, admin, sid)
        assert s["status"] == "ready", s
        assert [x["modes"] for x in s["statements"]] == [["UPI"], ["Card"]]
        rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()

        inv = {i["key"]: i for i in rv["invoices"]}
        assert len(inv) == 4  # one row per invoice, not per mode
        three = {m["mode"]: m for m in inv["INV-D-21"]["modes"]}
        assert inv["INV-D-21"]["total"] == "3000.00"
        assert three["UPI"]["status"] == "proposed" and three["Card"]["status"] == "proposed" and three["Cash"]["status"] == "to_record"
        legs = {(l["reference"], l["mode"]): m for m in rv["matches"] for l in m["left"]}
        assert legs[("INV-D-21", "UPI")]["right"][0]["reference"] == "U1"
        assert legs[("INV-D-21", "Card")]["right"][0]["reference"] == "C1"  # card leg only against the card statement
        assert legs[("INV-D-22", "UPI")]["right"][0]["reference"] == "U2"
        assert ("INV-B-23", "UPI") not in legs  # B series does not settle into TBDS
        assert {x["reference"] for x in rv["unmatched_right"]} == {"U3", "U4"}
        assert [(x["reference"], x["mode"]) for x in rv["to_record"]] == [("INV-D-21", "Cash")]

        assert c.post(f"/api/reco-sessions/{sid}/bulk-accept", headers=admin, json={"min_score": 1}).status_code == 200
        # A card leg can't be paired with a UPI receipt by hand either
        rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
        u4 = next(x["id"] for x in rv["unmatched_right"] if x["reference"] == "U4")
        d24 = next(x["id"] for x in rv["unmatched_left"] if x["reference"] == "INV-D-24")
        r = c.post(f"/api/reco-sessions/{sid}/manual-match", headers=admin, json={"left_ids": [d24], "right_ids": [u4]})
        assert r.status_code == 200, r.text

        # Cash: nothing is recorded until the user confirms, to the account the user picks
        cash_leg = rv["to_record"][0]["id"]
        assert c.post(f"/api/reco-sessions/{sid}/record-receipts", headers=admin, json={"record_ids": [d24], "deposit_account_id": cash}).status_code == 400
        r = c.post(f"/api/reco-sessions/{sid}/record-receipts", headers=admin, json={"record_ids": [cash_leg], "deposit_account_id": cash})
        assert r.status_code == 200 and r.json() == {"recorded": 1, "total": "500.00"}
        assert c.post(f"/api/reco-sessions/{sid}/record-receipts", headers=admin, json={"record_ids": [cash_leg], "deposit_account_id": cash}).status_code == 409

        rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
        three = {m["mode"]: m["status"] for m in {i["key"]: i for i in rv["invoices"]}["INV-D-21"]["modes"]}
        assert three == {"UPI": "accepted", "Card": "accepted", "Cash": "recorded"}

        prev = c.get(f"/api/reco-sessions/{sid}/export-preview", headers=admin).json()
        assert not prev["problems"], prev["problems"]
        rows = {(r["Invoice Number"], r["Payment Mode"]): r for r in prev["rows"]}
        assert rows[("INV-D-21", "UPI")]["Deposit To"] == "Paytm - TBDS"
        assert rows[("INV-D-21", "Credit Card")]["Deposit To"] == "Paytm - YMS-B"
        assert rows[("INV-D-21", "Cash")]["Deposit To"] == "Cash on hand" and rows[("INV-D-21", "Cash")]["Amount"] == 500
        over = rows[("INV-D-24", "UPI")]
        assert over["Amount"] == 450 and over["Amount Applied to Invoice"] == 400 and over["Advance"] == 50  # customer advance
        assert prev["advance"] == 50

        # Not linked to Zoho here: the direct-post preview explains, and nothing is posted
        zp = c.get(f"/api/reco-sessions/{sid}/zoho-preview", headers=admin).json()
        assert zp["ready"] == 0 and zp["items"] and all(i["problem"] for i in zp["items"])
    finally:
        c.patch(f"/api/admin/deposit-accounts/{tbds}", headers=admin, json={"invoice_ref_regex": ""})


def test_payments_cap_each_invoice_once_across_modes():
    """Live balance 1200 for an invoice whose UPI 1000 and Card 500 both arrive: 1000 applied, then 200 + 300 advance."""
    from types import SimpleNamespace as NS

    from app.export.zoho_payments import build_payments

    def leg(i, mode, amt):
        return NS(id=i, amount=Decimal(amt), mode=mode, excluded_reason=None, target_reference="INV-1", target_note=None,
                  target_customer="A", counterparty="A", target_balance=None, raw={"_invoice_total": "1500"}, reference="INV-1", date=None)

    def rec(i, amt, st):
        return NS(id=i, amount=Decimal(amt), statement_id=st, reference=f"R{i}", counterparty=None, date=None)

    def match(mid, l, r):
        return NS(id=mid, kind="one_to_one", reason="x", deposit_account_id=None, deposit_to=None,
                  items=[NS(side="L", record=l), NS(side="R", record=r)])

    s = NS(id=1, deposit_to=None, deposit_account_id=None)
    ms = [match(1, leg(1, "UPI", "1000"), rec(11, "1000", 7)), match(2, leg(2, "Card", "500"), rec(12, "500", 8))]
    pays, problems = build_payments(s, ms, deposits={7: (1, "UPI acct"), 8: (2, "Card acct")}, balances={"INV-1": Decimal("1200")})
    assert not problems
    assert [(p.deposit_to, p.applications, p.advance) for p in pays] == [
        ("UPI acct", [("INV-1", Decimal("1000"))], Decimal("0")),
        ("Card acct", [("INV-1", Decimal("200"))], Decimal("300")),
    ]


CARD_TERMINAL = """Date of Settlement Initiation,Merchant ID,Terminal ID,TXN DT,Batch Number,RRN,Mode of Payment,Scheme Name,Card Type,Card Category,Settlement Currency,Transaction Amount,Transaction Charges,GST,Net Settlement Amount,Transaction Date,Transaction ID,Transaction Type,Card Number,AUTHCODE,Card Program,UTR Transaction Reference No
30-APR-2026,1000001,EP1,29-APR-26,000205,611912576955,CARDS,VISA,CREDIT,Domestic Card,INR,135000,-2295,-413.1,132291.9,29-04-2026 12:18:44,a2f1,PURCHASE,************1413,008726,PREMIUM,
30-APR-2026,1000001,EP1,TID Subtotal,,,,,,,,135000,-2295,-413.1,132291.9,,,,,,,
30-APR-2026,1000001,EP2,29-APR-26,000216,611917223381,CARDS,VISA,DEBIT,Domestic Card,INR,1390,-5.56,0,1384.44,29-04-2026 17:18:34,399c,PURCHASE,************9796,278674,PREMIUM,
30-APR-2026,1000001,EP2,29-APR-26,000217,611917223399,CARDS,VISA,DEBIT,Domestic Card,INR,500,-2,0,498,29-04-2026 18:00:00,399d,REFUND,************9796,278675,PREMIUM,
Grand Total,,,,,,,,,,,136390,-2300.56,-413.1,133676.34,,,,,,,
"""


def test_card_terminal_settlement_reads_with_the_standard_statement_layout(c, admin, horizon):
    up = c.post(f"/api/clients/{horizon['id']}/uploads", headers=admin,
                files=[("files", ("05.csv", CARD_TERMINAL.encode(), "text/csv"))]).json()[0]["id"]
    d = c.post(f"/api/clients/{horizon['id']}/uploads/{up}/detect", headers=admin).json()
    assert d["role"] == "statement" and d["modes"] == ["Card"], d
    fit = next(f for f in d["fits"] if f["kind"] == "statement")
    assert fit["rows"] == 2 and fit["total"] == "136390.00"  # subtotals, the grand total and the refund are left out
