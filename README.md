# My Accountant

White-label reconciliation and accounting automation for CA firms, built by
Sreshta Business Finance Advisory LLP. Each firm signs in under its own name
and logo; data is isolated firm → client → org (Zoho or Tally company).

This repository is at **Phase 1** of the build plan: the reconciliation engine,
the review-and-approve screen and the Zoho Customer Payments import sheet,
piloted on Horizon Tech Trading LLP's Daily Billing vs Paytm data. Phase 0
foundations (login, permissions, audit log, tenancy) are in place underneath.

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

Needs Python 3.12+, Node 22, PostgreSQL 16.

```bash
# backend
cd backend
pip install -r requirements.txt
scripts/create_db.sh                # creates my_accountant + the two roles (uses sudo -u postgres)
alembic upgrade head
python scripts/seed.py              # firm, users, Horizon client and org, built-in profiles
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

Tests: `cd backend && python -m pytest -q` (creates and drops `my_accountant_test`).

## Layout

```
backend/
  app/core/       config, db + tenant scoping, security, permission checks, audit writer, storage
  app/models.py   firm, user, client, org, grant, audit event, profile, rule set, upload,
                  job, reco session, record, match, export batch
  app/ingest/     file parser driven by source profiles; built-in profiles and rule sets
  app/reco/       engine (pure, no database) and session service
  app/export/     Zoho Customer Payments sheet
  app/jobs/       job runner (thread locally, Celery in production)
  app/api/        auth, admin, files/profiles/rules, reco, audit
  alembic/        migrations (0001 creates schema, row-level security and role grants; 0002, 0003 add to it)
  scripts/        create_db.sh, seed.py, Horizon fixture builder and benchmark
frontend/         React + TypeScript + Tailwind (shadcn-style components)
```

## Next

- Confirm the payment import columns with one test import into Horizon's Zoho org.
- Run a real month with the raw Daily Billing, Paytm and Zoho invoice export files.
- Profile builder screen (the API is there: `/api/uploads/{id}/columns`, `/api/profiles/test`).
- Then Phase 2 (Banking reuses this engine) and Phase 3 (Zoho API posting).
