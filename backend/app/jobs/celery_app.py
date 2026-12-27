from celery import Celery

from app.core.config import get_settings

settings = get_settings()
celery = Celery("my_accountant", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.task_acks_late = True
celery.conf.worker_prefetch_multiplier = 1
MAIL_EVERY = 120
# One not started by the time the next is due is dropped, so they don't pile up behind long jobs.
celery.conf.beat_schedule = {"mail": {"task": "check_mail", "schedule": MAIL_EVERY, "options": {"expires": MAIL_EVERY - 10}},
                             "whatsapp": {"task": "take_whatsapp", "schedule": 30, "options": {"expires": 25}},
                             "otp": {"task": "forget_otp", "schedule": 60, "options": {"expires": 50}}}


@celery.task(name="check_mail", ignore_result=True)
def check_mail() -> None:
    from app.portal import mailbox

    mailbox.check_all()


@celery.task(name="take_whatsapp", ignore_result=True)
def take_whatsapp() -> None:
    from app.portal import whatsapp

    whatsapp.take_all()


@celery.task(name="forget_otp", ignore_result=True)
def forget_otp() -> None:
    from app.core.db import db_session
    from app.registration import service

    with db_session(None) as db:
        service.otp_sweep(db)


@celery.task(name="run_job")
def run_job(job_id: int, firm_id: int) -> None:
    import app.jobs.tasks  # noqa: F401  (registers tasks)
    from app.jobs.runner import execute

    execute(job_id, firm_id)
