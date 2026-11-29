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
    load = service.load_records(db, s, progress)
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
