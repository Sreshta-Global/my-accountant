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
    progress(80, "Suggesting ledgers for the rest")
    suggested = bank.suggest_all(db, s)
    s.stats = {"load": loaded, "matched": matched, "suggested": suggested}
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
    from app.audit import gst
    from app.models import AuditRun

    job = db.get(Job, job_id)
    r = db.scalar(select(AuditRun).where(AuditRun.job_id == job_id))
    stats = gst.run_gst(db, r, progress)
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
