"""Rebuild Horizon test inputs from the manual TBDS mapping workbook.

The raw Daily Billing sheet and Paytm statements are not in the project files,
only the manual workbook built from them. This script reverses that workbook
into the two raw inputs the app expects:

  daily_billing.csv   one row per invoice, with UPI TBDS and Card columns
  paytm_tbds.csv      one row per Paytm receipt
  manual_answers.csv  what the manual work concluded per invoice leg (the benchmark)

What cannot be rebuilt is left out and counted:
  * split receipts (the workbook shows only their total, not each receipt), and
  * August 5-31, where Paytm gave only daily totals.

The output holds real client data, so it is written outside git (tests/fixtures/horizon
is gitignored). Usage:

    python scripts/build_horizon_fixtures.py /path/to/Horizon_Paytm_TBDS_Mapping_Apr-Oct_2026.xlsx
"""

import csv
import sys
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "horizon"

# Two splits whose parts are known from the Zoho review workbook.
KNOWN_SPLITS = {
    "INV-D-FY26-1123": [("19-Oct-26", "************5361", 140000), ("19-Oct-26", "************0012", 34800)],
    "INV-D-FY26-584": [("19-Jul-26", "************3738", 200000), ("19-Jul-26", "************1830", 241810)],
}


def main(src: str) -> None:
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    legs = list(wb["Invoice Mapping"].iter_rows(values_only=True))[1:]
    unmatched = list(wb["Unmatched Paytm Receipts"].iter_rows(values_only=True))[1:]

    invoices: "OrderedDict[str, dict]" = OrderedDict()
    receipts: dict[str, dict] = {}
    answers = []
    dropped = {"august_day_level": 0, "split_unknown_parts": 0}

    for (inv_date, inv_no, cust, col, amt, status, conf, basis, sdate, payers, received, diff, fileref, brow) in legs:
        basis = basis or ""
        if "Aug" in basis and ("day-level" in basis or "no transaction detail" in basis):
            dropped["august_day_level"] += 1
            continue
        refs = [r.strip() for r in (fileref or "").split(";") if r.strip()]
        if len(refs) > 1:
            if inv_no in KNOWN_SPLITS:
                parts = KNOWN_SPLITS[inv_no]
                for ref, (d, payer, a) in zip(sorted(refs), parts):
                    receipts.setdefault(ref, {"date": d, "payer": payer, "amount": a, "ref": ref})
            else:
                dropped["split_unknown_parts"] += 1
                continue
        elif len(refs) == 1:
            ref = refs[0]
            receipts.setdefault(
                ref, {"date": (sdate or "").split(",")[0].strip(), "payer": payers, "amount": received, "ref": ref}
            )
        inv = invoices.setdefault(
            inv_no,
            {"Date": inv_date.strftime("%d-%m-%Y"), "Invoice No": inv_no, "Customer Name": cust, "UPI TBDS": "", "Card": "", "Billing Row": brow},
        )
        inv[col] = amt
        answers.append(
            {"invoice": inv_no, "mode": col, "amount": amt, "manual_status": status, "manual_basis": basis, "manual_receipts": " ; ".join(sorted(refs))}
        )

    for sdate, payer, amount, pfile, prow, _hint in unmatched:
        ref = f"{pfile} r{prow}"
        d = sdate.strftime("%d-%b-%y") if isinstance(sdate, datetime) else sdate
        receipts.setdefault(ref, {"date": d, "payer": payer, "amount": amount, "ref": ref})

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "daily_billing.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["Date", "Invoice No", "Customer Name", "Invoice Amt", "UPI TBDS", "Card", "Billing Row"])
        w.writeheader()
        for inv in invoices.values():
            total = sum(float(inv[c]) for c in ("UPI TBDS", "Card") if inv[c] != "")
            w.writerow({**inv, "Invoice Amt": total})
    with open(OUT / "paytm_tbds.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Settlement Date", "Payer Name", "Amount Received", "Transaction ID"])
        for r in sorted(receipts.values(), key=lambda r: (datetime.strptime(r["date"], "%d-%b-%y"), r["ref"])):
            w.writerow([r["date"], r["payer"], r["amount"], r["ref"]])
    with open(OUT / "manual_answers.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(answers[0]))
        w.writeheader()
        w.writerows(answers)
    print(f"invoices={len(invoices)} legs={len(answers)} receipts={len(receipts)} dropped={dropped} -> {OUT}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/mnt/project-files/horizon-upi-mapping/Horizon_Paytm_TBDS_Mapping_Apr-Oct_2026.xlsx")
