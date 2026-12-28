from sqlalchemy import select

from app.core.audit import audit
from app.models import Job, RecoSession, User
from app.jobs.runner import task
from app.reco import service


@task("reco_run")
def reco_run(db, job_id: int, progress) -> dict:
    job = db.get(Job, job_id)
    s = db.scalar(select(RecoSession).where(RecoSession.job_id == job_id))
    s.status = "running"
    load = service.reload_keeping_accepted(db, s, progress)  # a first run has nothing to keep
    stats = service.run_engine(db, s, progress)
    s.stats = {**stats, "load": load}
    s.status = "ready"
    actor = db.get(User, job.created_by) if job.created_by else None
    audit(db, actor, "reco.run", "reco_session", s.id, client_id=s.client_id, org_id=s.org_id, after={"load": load, "stats": stats})
    return {"session_id": s.id, **load}


@task("reco_run:failed")
def reco_run_failed(db, job_id: int, message: str) -> None:
    s = db.scalar(select(RecoSession).where(RecoSession.job_id == job_id))
    if s:
        s.status = "failed"
        s.stats = {**(s.stats or {}), "error": message}


@task("bank_run")
def bank_run(db, job_id: int, progress) -> dict:
    from app.banking import service as bank
    from app.models import BankSession

    job = db.get(Job, job_id)
    s = db.scalar(select(BankSession).where(BankSession.job_id == job_id))
    s.status = "running"
    loaded = bank.load(db, s, progress)
    matched = bank.match(db, s, progress)
    learned = None
    if s.source == "zoho":
        from app.banking import history
        from app.models import Org
        from app.zoho import connection

        org = db.get(Org, s.org_id)
        if history.needs_read(org):
            progress(70, "Reading how Zoho booked payments before")
            learned = history.read(db, org, connection.client_for(db, org.id), lambda p, m: progress(70 + p // 10, m))
    progress(80, "Suggesting ledgers for the rest")
    suggested = bank.suggest_all(db, s)
    s.stats = {"load": loaded, "matched": matched, "suggested": suggested, **({"history": learned} if learned else {})}
    bank.refresh_stats(db, s)
    s.status = "ready"
    actor = db.get(User, job.created_by) if job.created_by else None
    audit(db, actor, "bank.run", "bank_session", s.id, client_id=s.client_id, org_id=s.org_id, after=s.stats)
    return {"session_id": s.id, **loaded}


@task("bank_run:failed")
def bank_run_failed(db, job_id: int, message: str) -> None:
    from app.models import BankSession

    s = db.scalar(select(BankSession).where(BankSession.job_id == job_id))
    if s:
        s.status = "failed"
        s.stats = {**(s.stats or {}), "error": message}


@task("bank_history")
def bank_history(db, job_id: int, progress) -> dict:
    """Read Zoho's history again for a company (Banking › Read Zoho history again); open sessions' suggestions are redone."""
    from app.banking import history, service as bank
    from app.models import BankSession, Org
    from app.zoho import connection

    job = db.get(Job, job_id)
    org = db.get(Org, int((job.result or {})["org_id"]))
    out = history.read(db, org, connection.client_for(db, org.id), progress, force=True)
    progress(90, "Suggesting again on open banking sessions")
    for s in db.scalars(select(BankSession).where(BankSession.org_id == org.id, BankSession.status == "ready")):
        bank.suggest_all(db, s)
        bank.refresh_stats(db, s)
    actor = db.get(User, job.created_by) if job.created_by else None
    audit(db, actor, "bank.history", "org", org.id, client_id=org.client_id, org_id=org.id, after=out)
    return out


@task("bill_read")
def bill_read(db, job_id: int, progress) -> dict:
    from app.bills import service as bills
    from app.models import BillBatch

    job = db.get(Job, job_id)
    b = db.scalar(select(BillBatch).where(BillBatch.job_id == job_id))
    out = bills.read_batch(db, b, progress)
    b.status = "ready"
    actor = db.get(User, job.created_by) if job.created_by else None
    audit(db, actor, "bills.read", "bill_batch", b.id, client_id=b.client_id, org_id=b.org_id, after=out)
    return {"batch_id": b.id, **out}


@task("bill_read:failed")
def bill_read_failed(db, job_id: int, message: str) -> None:
    from app.models import BillBatch

    b = db.scalar(select(BillBatch).where(BillBatch.job_id == job_id))
    if b:
        b.status = "failed"
        b.stats = {**(b.stats or {}), "error": message}


@task("sales_read")
def sales_read(db, job_id: int, progress) -> dict:
    from app.models import SalesBatch
    from app.sales import service as sales

    job = db.get(Job, job_id)
    b = db.scalar(select(SalesBatch).where(SalesBatch.job_id == job_id))
    out = sales.read_batch(db, b, progress)
    b.status = "ready"
    actor = db.get(User, job.created_by) if job.created_by else None
    audit(db, actor, "sales.read", "sales_batch", b.id, client_id=b.client_id, org_id=b.org_id, after=out)
    return {"batch_id": b.id, **out}


@task("sales_read:failed")
def sales_read_failed(db, job_id: int, message: str) -> None:
    from app.models import SalesBatch

    b = db.scalar(select(SalesBatch).where(SalesBatch.job_id == job_id))
    if b:
        b.status = "failed"
        b.stats = {**(b.stats or {}), "error": message}


@task("audit_run")
def audit_run(db, job_id: int, progress) -> dict:
    from app.audit import gst, tds
    from app.models import AuditRun

    job = db.get(Job, job_id)
    r = db.scalar(select(AuditRun).where(AuditRun.job_id == job_id))
    stats = (tds.run if r.area == tds.AREA else gst.run_gst)(db, r, progress)
    actor = db.get(User, job.created_by) if job.created_by else None
    audit(db, actor, "audit.done", "audit_run", r.id, client_id=r.client_id, org_id=r.org_id,
          after={"status": r.status, "checks": stats["checks"], "read": stats["read"], "pending": stats["pending"]})
    return {"run_id": r.id, "status": r.status}


@task("audit_run:failed")
def audit_run_failed(db, job_id: int, message: str) -> None:
    from app.models import AuditRun

    r = db.scalar(select(AuditRun).where(AuditRun.job_id == job_id))
    if r:
        r.status = "failed"
        r.stats = {**(r.stats or {}), "error": message}


@task("returns_reco")
def returns_reco(db, job_id: int, progress) -> dict:
    from app.audit import recon
    from app.models import ReturnReco

    job = db.get(Job, job_id)
    r = db.scalar(select(ReturnReco).where(ReturnReco.job_id == job_id))
    stats = recon.run(db, r, progress)
    actor = db.get(User, job.created_by) if job.created_by else None
    audit(db, actor, "audit.returns_reco_done", "return_reco", r.id, client_id=r.client_id, org_id=r.org_id,
          after={"status": r.status, "fy": r.fy, "files": stats.get("files"), "read": stats.get("read")})
    return {"reco_id": r.id, "status": r.status}


@task("returns_reco:failed")
def returns_reco_failed(db, job_id: int, message: str) -> None:
    from app.models import ReturnReco

    r = db.scalar(select(ReturnReco).where(ReturnReco.job_id == job_id))
    if r:
        r.status = "failed"
        r.stats = {**(r.stats or {}), "error": message}


@task("draft_read")
def draft_read(db, job_id: int, progress) -> dict:
    """The text of a file chosen for a notice's reply."""
    from app.drafting import extract
    from app.models import DraftFile
    from app.portal import files

    f = db.scalar(select(DraftFile).where(DraftFile.job_id == job_id))
    if f is None:  # taken off the draft meanwhile
        return {}
    r = extract.read(f.filename, files.load(f.storage_key))
    f.text, f.names, f.scanned, f.warning = r.text, r.names, r.scanned, (r.warning or "")[:300] or None
    f.state = "ready" if r.text else "failed"
    return {"characters": len(r.text)}


@task("draft_read:failed")
def draft_read_failed(db, job_id: int, message: str) -> None:
    from app.models import DraftFile

    f = db.scalar(select(DraftFile).where(DraftFile.job_id == job_id))
    if f:
        f.state, f.warning = "failed", "This file could not be read"


@task("registration_read")
def registration_read(db, job_id: int, progress) -> dict:
    """What a paper for a GST registration says, against the answers. Only what was found is kept, not the text."""
    from app.models import RegFile, RegItem, Registration
    from app.portal import files
    from app.portal.view import today
    from app.registration import check

    f = db.scalar(select(RegFile).where(RegFile.job_id == job_id))
    if f is None:  # removed meanwhile, or being read again
        return {}
    i = db.get(RegItem, f.item_id)
    f.found = check.check(i, db.get(Registration, i.registration_id).details, f.filename, files.load(f.storage_key), today())
    f.state = "ready"
    return {"say": f.found["say"]}


@task("registration_sort")
def registration_sort(db, job_id: int, progress) -> dict:
    """Puts a file from the work tracker under its document, when it is clear which."""
    from app.models import RegTrackerFile
    from app.portal import files
    from app.registration import sort

    f = db.scalar(select(RegTrackerFile).where(RegTrackerFile.job_id == job_id, RegTrackerFile.state == "sorting").with_for_update())
    if f is None:
        return {}
    n = len(sort.sort(db, f))
    if n:  # the checklist has it now, under a name of its own
        key, f.storage_key = f.storage_key, None
        db.commit()
        files.remove([key])
    return {"placed": n}


@task("registration_sort:failed")
def registration_sort_failed(db, job_id: int, message: str) -> None:
    from app.models import RegTrackerFile

    f = db.scalar(select(RegTrackerFile).where(RegTrackerFile.job_id == job_id, RegTrackerFile.state == "sorting"))
    if f:
        f.state = "new"  # a person places it


@task("registration_read:failed")
def registration_read_failed(db, job_id: int, message: str) -> None:
    from app.models import RegFile

    f = db.scalar(select(RegFile).where(RegFile.job_id == job_id))
    if f:
        f.state, f.found = "ready", {"lines": [{"ok": None, "text": "The app could not read this file. Open it and look."}], "say": "none", "address": ""}
