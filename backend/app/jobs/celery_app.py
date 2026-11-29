from celery import Celery

from app.core.config import get_settings

settings = get_settings()
celery = Celery("my_accountant", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.task_acks_late = True
celery.conf.worker_prefetch_multiplier = 1


@celery.task(name="run_job")
def run_job(job_id: int, firm_id: int) -> None:
    import app.jobs.tasks  # noqa: F401  (registers tasks)
    from app.jobs.runner import execute

    execute(job_id, firm_id)
