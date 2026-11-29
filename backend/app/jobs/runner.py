"""Background jobs.

Locally (no Redis configured) jobs run in a worker thread inside the API
process, so nothing else needs installing. With MA_REDIS_URL set and
MA_JOBS_EAGER=false they go to Celery workers, so heavy work (OCR, big
matches) never blocks other users.
"""

from __future__ import annotations

import logging
import threading
import traceback
from datetime import datetime, timezone

from app.core.config import get_settings
from app.core.db import db_session
from app.models import Job

log = logging.getLogger(__name__)
TASKS: dict = {}


def task(name: str):
    def deco(fn):
        TASKS[name] = fn
        return fn

    return deco


def execute(job_id: int, firm_id: int) -> None:
    """Run a job to completion in its own transactions (progress is visible to pollers)."""

    def progress(pct: int, msg: str) -> None:
        with db_session(firm_id) as db:
            j = db.get(Job, job_id)
            j.progress, j.message = pct, msg

    with db_session(firm_id) as db:
        j = db.get(Job, job_id)
        j.status = "running"
        jtype = j.type
    try:
        with db_session(firm_id) as db:
            result = TASKS[jtype](db, job_id, progress)
        with db_session(firm_id) as db:
            j = db.get(Job, job_id)
            j.status, j.progress, j.result = "done", 100, result
            j.finished_at = datetime.now(timezone.utc)
    except Exception as e:  # noqa: BLE001
        log.exception("job %s failed", job_id)
        with db_session(firm_id) as db:
            j = db.get(Job, job_id)
            j.status, j.message = "failed", f"{type(e).__name__}: {e}"
            j.result = {"trace": traceback.format_exc()[-2000:]}
            j.finished_at = datetime.now(timezone.utc)
            failed = TASKS.get(jtype + ":failed")
            if failed:
                failed(db, job_id, str(e))


def enqueue(job_id: int, firm_id: int) -> None:
    """Call after the transaction that created the job has committed."""
    s = get_settings()
    if s.redis_url and not s.jobs_eager:
        from app.jobs.celery_app import run_job

        run_job.delay(job_id, firm_id)
    else:
        threading.Thread(target=execute, args=(job_id, firm_id), daemon=True).start()
