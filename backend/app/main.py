import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.jobs.tasks  # noqa: F401  (registers background tasks)
from app.api import admin, audit, audit_log, auth, banking, bills, books, drafting, eco, files, fixed_assets, mailbox, messages, payroll, payroll_leave, payroll_letters, payroll_registers, portal, portal_admin, portal_files, portal_messages, portal_registration, proposals, reco, registration, roc, roc_appoint, roc_call, roc_leave, roc_mca, roc_offline, roc_place, roc_remove, roc_resolve, roc_work, roc_year, sales, statements, tally, tds, tracker, whatsapp, zoho
from app.core.config import get_settings

logging.basicConfig(level=logging.INFO)

settings = get_settings()
app = FastAPI(title="My Accountant API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (auth.router, admin.router, files.router, reco.router, banking.router, bills.router, sales.router, eco.router, zoho.router, audit_log.router, audit.router, books.router, statements.router, fixed_assets.router, tally.router, tds.router, portal.router, portal_admin.router, portal_files.router, portal_messages.router, mailbox.router, whatsapp.router, tracker.router, messages.router, drafting.router, registration.router, portal_registration.router, proposals.router, payroll.router, payroll_leave.router, payroll_letters.router, payroll_registers.router, roc.router, roc_year.router, roc_work.router, roc_appoint.router, roc_leave.router, roc_place.router, roc_call.router, roc_mca.router, roc_offline.router, roc_remove.router, roc_resolve.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"ok": True}
