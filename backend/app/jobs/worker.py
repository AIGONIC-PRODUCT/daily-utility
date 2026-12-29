"""ARQ worker entrypoint: `arq app.jobs.worker.WorkerSettings`."""
from __future__ import annotations

from arq import cron
from arq.connections import RedisSettings

from app.core.config import settings
from app.jobs.tasks import (
    cleanup_expired_otp_records_job,
    deliver_notification_job,
    generate_invoice_pdf_job,
    process_payment_webhook_followup_job,
    scheduled_booking_reminder_job,
)


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url or "redis://redis:6379/0")
    functions = [
        deliver_notification_job,
        generate_invoice_pdf_job,
        process_payment_webhook_followup_job,
        scheduled_booking_reminder_job,
        cleanup_expired_otp_records_job,
    ]
    cron_jobs = [
        cron(cleanup_expired_otp_records_job, hour=3, minute=15),
    ]
    max_tries = 3
    job_timeout = 60
    keep_result = 3600
    retry_jobs = True
    poll_delay = 0.5
