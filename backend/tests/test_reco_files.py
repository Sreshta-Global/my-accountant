"""After matching: replace / add / remove files (accepted matches whose lines remain stay accepted), lock the files,
delete a reconciliation, download the workbook and upload it back with "Match to" filled in."""

import io

import openpyxl

from tests.test_api import admin, c, deposit_accounts, horizon, ids, wait_ready  # noqa: F401 (fixtures)

BILLING = """Date,Invoice No,Customer Name,Invoice Amt,UPI,Card,Cash
01-11-2026,INV-F-1,Mr. One,1000,1000,,
01-11-2026,INV-F-2,Ms. Two,800,800,,
01-11-2026,INV-F-3,Mr. Three,700,700,,
01-11-2026,INV-F-4,Ms. Four,900,,900,
"""
UPI = """Settlement Date,Payer Name,Amount Received,Transaction ID
02-Nov-26,MR ONE,1000,UF1
02-Nov-26,MS TWO,800,UF2
05-Nov-26,SOMEONE ELSE,690,UF3
"""
UPI_FIXED = UPI + "02-Nov-26,MR THREE,700,UF4\n"
CARD = """Settlement Date,Payer Name,Amount Received,Transaction ID
02-Nov-26,************4421,900,CF1
"""


def _up(c, admin, cid, name, data):
    return c.post(f"/api/clients/{cid}/uploads", headers=admin, files=[("files", (name, data.encode(), "text/csv"))]).json()[0]["id"]


def _session(c, admin, horizon):
    cid = horizon["id"]
    profiles, rules = ids(c, admin, cid)
    org = horizon["orgs"][0]["id"]
    deps = deposit_accounts(c, admin, org)
    bill, upi = _up(c, admin, cid, "billing f.csv", BILLING), _up(c, admin, cid, "upi f.csv", UPI)
    body = {"name": "Files test", "org_id": org, "input_type": "A", "ruleset_id": rules["collections_vs_statement"],
            "left_upload_id": bill, "left_profile_id": profiles["billing_sheet_modes"],
            "statements": [{"upload_id": upi, "profile_id": profiles["payment_statement"], "modes": ["UPI"], "deposit_account_id": deps["Paytm - TBDS"]}]}
    r = c.post(f"/api/clients/{cid}/reco-sessions", headers=admin, json=body)
    assert r.status_code == 200, r.text
    s = wait_ready(c, admin, r.json()["id"])
    return s, body, profiles, deps


def test_replace_add_remove_files_keeps_accepted(c, admin, horizon):
    s, body, profiles, deps = _session(c, admin, horizon)
    sid, cid = s["id"], horizon["id"]
    rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
    one = next(m for m in rv["matches"] if m["left"][0]["reference"] == "INV-F-1")
    assert c.post(f"/api/matches/{one['id']}/accept", headers=admin, json={}).status_code == 200

    fx = c.get(f"/api/reco-sessions/{sid}/files", headers=admin).json()
    assert fx["lock"]["locked"] is False
    st = fx["statements"][0]
    new = {"left_upload_id": body["left_upload_id"], "left_profile_id": body["left_profile_id"], "statements": [
        {**{k: st[k] for k in ("id", "profile_id", "modes", "deposit_account_id")}, "upload_id": _up(c, admin, cid, "upi f fixed.csv", UPI_FIXED)},
        {"upload_id": _up(c, admin, cid, "card f.csv", CARD), "profile_id": profiles["payment_statement"], "modes": ["Card"],
         "deposit_account_id": deps["Paytm - YMS-B"]}]}
    chk = c.post(f"/api/reco-sessions/{sid}/files/check", headers=admin, json=new).json()
    assert chk["kept"] == 1 and chk["dropped"] == 0
    r = c.put(f"/api/reco-sessions/{sid}/files", headers=admin, json=new)
    assert r.status_code == 200, r.text
    s2 = wait_ready(c, admin, sid)
    assert len(s2["statements"]) == 2
    rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
    acc = [m for m in rv["matches"] if m["status"] == "accepted"]
    assert [m["left"][0]["reference"] for m in acc] == ["INV-F-1"]  # still accepted after the file was replaced
    legs = {m["left"][0]["reference"]: m["right"][0]["reference"] for m in rv["matches"]}
    assert legs["INV-F-3"] == "UF4" and legs["INV-F-4"] == "CF1"

    # Remove the card statement again: its proposal goes, the UPI one stays.
    new["statements"] = [new["statements"][0] | {"id": s2["statements"][0]["id"]}]
    assert c.put(f"/api/reco-sessions/{sid}/files", headers=admin, json=new).status_code == 200
    s3 = wait_ready(c, admin, sid)
    assert len(s3["statements"]) == 1
    rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
    assert [m["left"][0]["reference"] for m in rv["matches"] if m["status"] == "accepted"] == ["INV-F-1"]

    # Lock: no more changes or delete; only a firm admin unlocks.
    assert c.post(f"/api/reco-sessions/{sid}/lock-files", headers=admin).json()["locked"] is True
    assert c.put(f"/api/reco-sessions/{sid}/files", headers=admin, json=new).status_code == 423
    assert c.delete(f"/api/reco-sessions/{sid}", headers=admin).status_code == 423
    assert c.post(f"/api/reco-sessions/{sid}/unlock-files", headers=admin).json()["locked"] is False
    assert c.delete(f"/api/reco-sessions/{sid}", headers=admin).status_code == 200
    assert c.get(f"/api/reco-sessions/{sid}/review", headers=admin).status_code == 404


def test_workbook_and_upload_back(c, admin, horizon):
    s, *_ = _session(c, admin, horizon)
    sid = s["id"]
    r = c.get(f"/api/reco-sessions/{sid}/workbook", headers=admin)
    assert r.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert {"About", "Invoices", "Matched", "To review", "Statement not matched", "Billing not matched"} <= set(wb.sheetnames)
    ws = wb["Statement not matched"]
    head = [c_.value for c_ in ws[1]]
    rows = {ws.cell(i, head.index("Reference") + 1).value: i for i in range(2, ws.max_row + 1)}
    assert "UF3" in rows
    ws.cell(rows["UF3"], head.index("Match to") + 1, "INV-F-3")
    buf = io.BytesIO()
    wb.save(buf)
    # Matching runs again before the upload (line ids change): the lines are found by date, amount and reference.
    fx = c.get(f"/api/reco-sessions/{sid}/files", headers=admin).json()
    again_body = {"left_upload_id": fx["left"]["upload_id"], "left_profile_id": fx["left"]["profile_id"],
                  "statements": [{k: x[k] for k in ("id", "upload_id", "profile_id", "modes", "deposit_account_id")} for x in fx["statements"]]}
    assert c.put(f"/api/reco-sessions/{sid}/files", headers=admin, json=again_body).status_code == 200
    wait_ready(c, admin, sid)
    up = c.post(f"/api/reco-sessions/{sid}/unmatched-upload", headers=admin,
                files={"file": ("filled.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert up.status_code == 200, up.text
    p = up.json()
    assert len(p["pairs"]) == 1 and p["pairs"][0]["difference"] == "-10.00", p
    ap = c.post(f"/api/reco-sessions/{sid}/unmatched-apply", headers=admin,
                json={"pairs": [{"left_ids": x["left_ids"], "right_ids": x["right_ids"]} for x in p["pairs"]]}).json()
    assert ap == {"accepted": 1, "failed": []}
    rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
    assert "UF3" not in {x["reference"] for x in rv["unmatched_right"]}
    # The same sheet again: the line is already matched now.
    again = c.post(f"/api/reco-sessions/{sid}/unmatched-upload", headers=admin, files={"file": ("filled.xlsx", buf.getvalue(), "application/octet-stream")}).json()
    assert again["pairs"] == [] and again["problems"]
    # A workbook of another reconciliation is refused.
    wb["About"]["B2"] = sid + 999
    b2 = io.BytesIO()
    wb.save(b2)
    assert c.post(f"/api/reco-sessions/{sid}/unmatched-upload", headers=admin, files={"file": ("x.xlsx", b2.getvalue(), "application/octet-stream")}).status_code == 400


def test_exported_match_blocks_losing_its_line(c, admin, horizon):
    s, body, profiles, deps = _session(c, admin, horizon)
    sid, cid = s["id"], horizon["id"]
    rv = c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()
    one = next(m for m in rv["matches"] if m["left"][0]["reference"] == "INV-F-1")
    c.post(f"/api/matches/{one['id']}/accept", headers=admin, json={})
    assert c.post(f"/api/reco-sessions/{sid}/export", headers=admin, json={"format": "csv"}).status_code == 200
    assert c.get(f"/api/reco-sessions/{sid}/review", headers=admin).json()["session"]["files_lock"]["exports"] == 1
    st = c.get(f"/api/reco-sessions/{sid}/files", headers=admin).json()["statements"][0]
    without = "\n".join(l for l in UPI.splitlines() if "UF1" not in l) + "\n"
    new = {"left_upload_id": body["left_upload_id"], "left_profile_id": body["left_profile_id"], "statements": [
        {**{k: st[k] for k in ("id", "profile_id", "modes", "deposit_account_id")}, "upload_id": _up(c, admin, cid, "upi no uf1.csv", without)}]}
    chk = c.post(f"/api/reco-sessions/{sid}/files/check", headers=admin, json=new).json()
    assert chk["dropped"] == 1 and chk["dropped_exported"] == [one["id"]]
    assert c.put(f"/api/reco-sessions/{sid}/files", headers=admin, json=new).status_code == 409
    assert c.get(f"/api/reco-sessions/{sid}/files", headers=admin).json()["statements"][0]["upload_id"] == st["upload_id"]  # nothing changed
