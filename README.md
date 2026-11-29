# My Accountant

White-label reconciliation and accounting automation for CA firms, built by
Sreshta Business Finance Advisory LLP. Each firm signs in under its own name
and logo; data is isolated firm → client → org (Zoho or Tally company).

Phase 0 (login, permissions, audit log, tenancy) and Phase 1 (the reconciliation
engine, review screen and Zoho Customer Payments sheet, piloted on Horizon Tech
Trading LLP's Daily Billing vs Paytm data) are built. Phase 2 has Banking and
Bills. Posting straight into Zoho (and attaching bill files) waits for the Zoho
connection in Phase 3. GSTR-2B vs purchase register is drafted on the
`wip/gstr2b` branch and paused.

## What works now

- **Sign-in** with email and password, optional authenticator-app 2FA, firm
  branding on the login page (`/login?firm=<slug>`) and in the top bar.
- **Tenancy**: every client-data table carries `firm_id` and is protected by
  Postgres row-level security, so one firm's rows are invisible to another even
  if an API check were missed. The API connects as a non-owner role.
- **Permissions**: platform admin, firm admin, and per-user grants of
  `client × module × action` (view, prepare, approve, post), checked on every call.
- **Audit log**: append-only (the app role cannot update or delete it), written in
  the same transaction as the change. Sign-ins, uploads, runs, every accept,
  reject, note, manual pair and export.
- **Uploads**: drag and drop CSV/XLSX, several at once, or a .zip.
- **Two invoice-side input types**, picked per reconciliation:
  - **A. Billing sheet with collection modes**: invoice number plus the amount
    collected per mode (UPI, card, gateway, cash...). You choose which modes
    settle through the statement being reconciled.
  - **B. Zoho open invoices with payment reference**: POS invoices that carry the
    UPI transaction ID (matched exactly) or the card's last 6 digits (matched on
    the last 4, as statements mask the rest, and only with amount and date agreeing).
    Matching uses the balance due, so part-paid invoices work.
- **Source profiles**: map any file's columns to the common schema (date, amount,
  reference, payment reference, description, counterparty, mode). The built-ins are
  generic; a client's own layouts and rules are saved under that client only
  (the pilot client's are in `backend/scripts/presets/`).
- **Deposit To is mandatory**: each Zoho org has a list of deposit accounts (Admin),
  each optionally the default for a statement layout. A reconciliation cannot start
  or export without one, there is no free text, and every change is audited.
  The list is filled by uploading the org's Chart of Accounts export from Zoho
  (Accountant › Chart of Accounts › Export): bank, cash and payment clearing accounts
  are proposed, credit card and other current asset accounts are shown unticked, and
  the admin confirms. Names come from the file, and the Zoho account ID is kept for
  API posting later.
- **Reco engine** (`backend/app/reco/engine.py`): source-agnostic, rules are data.
  Passes: reference, exact amount in date window, near amount within tolerance,
  splits (several receipts → one leg), combined (one receipt → several legs),
  late (wider date window). Name similarity and payment-mode hints adjust the
  score; ties are never marked high confidence.
- **Zoho enrichment**: with a Zoho invoice export, legs of invoices already paid
  are skipped (no double recording), and invoices Zoho re-numbered are found by
  customer + amount.
- **Review screen**: proposals by confidence, accept / reject / note, bulk accept
  of high-confidence matches, unmatched lists on both sides with hand pairing
  (re-pair, split, combine), skipped legs, one editor at a time per session.
- **Zoho Customer Payments import sheet** (xlsx or csv) from accepted matches
  only; exported matches are stamped and frozen, so nothing is exported twice.
- **Banking** (Phase 2, first part):
  - Input: Zoho Banking › account › Uncategorized export (its two-row "Statement Details"
    layout is folded into one line per transaction), or a bank's own statement with debit and
    credit columns (HDFC, ICICI, SBI, Axis, Kotak and similar). Optional Zoho open invoices
    and open bills exports.
  - The bank account (Deposit To / Paid Through) is mandatory and comes from the org's list.
  - Narrations are read for channel (UPI, NEFT, RTGS, IMPS, ...), party and reference, with
    masked accounts and IFSCs ignored.
  - Credits are matched to open invoices and debits to open bills with the reco engine.
  - Every other line gets a type (expense, other income, transfer, drawings, contribution,
    tax payment, journal) and a ledger from the org's Chart of Accounts. Suggestions come from
    saved rules ("narration contains SALARY"), then past mappings of the same party, then
    built-in keywords. Rules are saved with "Remember" and apply immediately.
  - Approved lines become Zoho import sheets: Customer Payments, Vendor Payments, Expenses
    and Manual Journals, all against the bank account. Exported lines are frozen.
  - Permissions: `banking` view / prepare / approve / post.
- **Bills** (Phase 2):
  - Vendor list: Zoho's Vendors export, uploaded on the Bills page. Bills pick vendors from it,
    never free text; vendors dropped from a newer export are marked inactive.
  - Input: a folder (or several files, or a zip) of bills: PDF, photos and scans, Excel/CSV.
  - Reading, all on our own server: PDF text layer; scanned PDFs and photos with Tesseract OCR.
    When a PDF's text layer reads poorly (images inside, scanner OCR), the pages are OCR'd too
    and the better reading is kept. Handwritten bills are left to be typed in beside the preview.
  - Fields: seller GSTIN (check digit verified, common OCR slips repaired), bill number, date,
    taxable value, CGST/SGST/IGST, cess, round off, total (also from the amount in words and the
    Tally-style HSN tax summary), GST rate. Figures are cross-checked; differences are shown.
  - Vendor: remembered supplier, then GSTIN, then PAN, then name. Account: remembered supplier (90),
    remembered HSN/SAC (88), the account on the vendor's latest Zoho bills/expenses (85, read
    weekly), the built-in HSN/SAC map (75), words on the bill (70); only accounts in the org's
    Chart of Accounts. Until a person saves a bill, its vendor and account follow the best
    suggestion and are worked out again after Sync from Zoho, a vendor upload, and on review.
  - With a vendor the bill goes to Zoho as a Bill; without one as an Expense, which needs Paid
    Through. Duplicates (same file, or same supplier and bill number) are flagged.
  - Outputs: Zoho Bills and Expenses import sheets, and a zip of the files renamed by entry with
    an index, to attach. Exported bills are frozen.
  - From GSTR-2B (Bills › New › From GSTR-2B): the portal's Excel or JSON. Each supplier invoice
    becomes a bill (rates folded per invoice, IGST or CGST+SGST from the 2B, round-off carried);
    invoices Zoho already has for that vendor and bill number are set aside; reverse charge
    (posted as reverse charge, bill = taxable value), ITC not available and totals that don't add
    up are flagged. Credit/debit notes are listed, not posted (Vendor Credits later).
  - Vendors missing from Zoho: the review screen lists suppliers not in the vendor list (by GSTIN,
    else name). On confirm (bills `post` permission) they're created in Zoho as vendors
    (registered with GSTIN and state; without GSTIN only when ticked, as unregistered), after
    re-reading Zoho's list so an existing vendor is linked instead; then picked on their bills.
  - Permissions: `bills` view / prepare / approve / post.
- **Zoho Books API** (Admin › Zoho Books):
  - Several Zoho accounts per firm (e.g. one Zoho ID on the US data center, another on India): each is
    signed in separately ("Add another Zoho account"), named, signed in again or out on its own. Each
    link remembers the account that reaches its organization. One API client serves all data
    centers when Multi-DC is turned on for it in Zoho's API Console.
  - Each firm registers its own Server-based client in the Zoho API Console and saves the
    Client ID and Secret in Admin (the secret and every token are stored encrypted).
    Redirect URI: `<public_api_url>/api/zoho/callback`. Scopes are least privilege: read
    masters and open documents; create payments, expenses and bills; categorize bank lines.
  - The firm signs in to Zoho once. Every Zoho Books organization that sign-in can open is
    listed; an admin links each one to a company in the app, or adds it as a new client.
    Nothing is linked or created until the admin clicks (a likely match is only pre-selected).
  - Sync from Zoho reads the chart of accounts, bank and credit card accounts (Deposit To /
    Paid Through) and vendors. Nothing is written to Zoho by a sync.
  - Banking › New session from Zoho reads a bank account's uncategorized lines and all open
    invoices and bills live, then matches and suggests as before.
  - Post to Zoho (banking sessions and bill batches): accepted matches become customer or vendor
    payments applied to those invoices or bills; approved lines are categorized as expenses,
    other income, transfers, owner's contribution or drawings; approved bills become Bills (with
    a vendor) or Expenses, with the file attached. GST is mapped to the org's Zoho taxes.
    Journals stay on the Manual Journals sheet.
  - Safety: every write is logged before it is sent and can only be sent once (database-enforced).
    If Zoho gives no answer, the entry is held until an admin checks Zoho and marks it.
    The screen asks to post one entry first. Posted entries are frozen.
- **Chart of Accounts**: uploading Zoho's export in Admin fills the Deposit To list and keeps
  the org's full ledger list for Banking and Bills.
- **Background jobs**: matching runs as a job with progress; in-process locally,
  Celery + Redis when configured.

## Benchmark on Horizon data

`scripts/build_horizon_fixtures.py` rebuilds Daily Billing and Paytm inputs from
the manual TBDS workbook (Apr to Oct 2026), and `scripts/benchmark_horizon.py`
compares the engine with the manual result. On the 685 legs that can be
rebuilt, the manual work identified 619; the engine pairs 615 of those exactly
the same way. Of the rest, one manual pair was a swap the engine corrects (name
match), and one had a ₹63 difference beyond the ₹15 tolerance.

Not rebuildable from the workbook (so not in the benchmark): 32 split legs
whose individual receipts are not listed, and 107 August legs where Paytm only
gave daily totals. The raw Daily Billing and Paytm files are needed for those.

The rebuilt files contain real client data and are written to
`backend/tests/fixtures/horizon/`, which is gitignored.

## Run it locally

Needs Python 3.12+, Node 22, PostgreSQL 16, and Tesseract for scanned bills
(`brew install tesseract` on a Mac, `apt install tesseract-ocr` on Ubuntu). Without
Tesseract, scans and photos are typed in by hand.

```bash
# backend
cd backend
pip install -r requirements.txt
scripts/create_db.sh                # creates my_accountant + the two roles (uses sudo -u postgres)
alembic upgrade head
python scripts/seed.py              # firm, users, built-in profiles; no clients (--demo adds the Horizon demo client)
uvicorn app.main:app --reload       # http://127.0.0.1:8000/docs

# frontend (second terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173/login?firm=sreshta
```

Seeded sign-ins (password `ChangeMe-2026!`, change before sharing):

| Email | Role |
| --- | --- |
| admin@sreshta.local | Firm admin (everything in the firm) |
| staff@sreshta.local | Member: Horizon reco view + prepare only (cannot approve or export) |
| platform@myaccountant.local | Platform admin (creates firms) |

Or everything in Docker: `docker compose up --build`.

Tests: `cd backend && python -m pytest -q` (creates and drops `my_accountant_test`; Zoho is a stand-in, nothing is sent).

## Layout

```
backend/
  app/core/       config, db + tenant scoping, security, permission checks, audit writer, storage
  app/models.py   firm, user, client, org, grant, audit event, profile, rule set, upload,
                  job, reco session, record, match, export batch
  app/ingest/     file parser driven by source profiles; built-in profiles and rule sets
  app/reco/       engine (pure, no database) and session service
  app/banking/    narration reader, suggestions, banking session service
  app/bills/      bill reader (PDF text, OCR), field extraction, vendor/account suggestions, checks
  app/export/     Zoho Customer Payments sheet; banking sheets; Bills and Expenses sheets, files zip
  app/jobs/       job runner (thread locally, Celery in production)
  app/zoho/       Zoho Books API client (OAuth, paging, refresh), sync, posting plan and execution
  app/api/        auth, admin, files/profiles/rules, reco, banking, bills, zoho, audit
  alembic/        migrations (0001 creates schema, row-level security and role grants; 0002, 0003 add to it)
  scripts/        create_db.sh, seed.py, Horizon fixture builder and benchmark
frontend/         React + TypeScript + Tailwind (shadcn-style components)
```

## Next

- Confirm the payment import columns with one test import into Horizon's Zoho org.
- Run a real month with the raw Daily Billing, Paytm and Zoho invoice export files.
- Profile builder screen (the API is there: `/api/uploads/{id}/columns`, `/api/profiles/test`).
- Banking: test one import of each sheet in Zoho, and add layouts for the banks clients use.
- Bills: one test import of each sheet in Zoho; more sample bills to tune the reader.
- Zoho API: first live connection and one post of each kind (payment, expense, bill with file)
  to confirm Zoho's field names on a real org.
