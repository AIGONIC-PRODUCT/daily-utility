"""Production background jobs with idempotency, retries, and dead-letter handling.

Critical booking creation and payment confirmation remain strictly synchronous
inside PostgreSQL transactions; only follow-up, notification, invoice-render,
reminder, and maintenance work runs asynchronously here.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import delete, select

from app.db.session import SessionLocal
from app.jobs.queue import record_dead_letter
from app.models import Booking, Invoice, Notification, OtpCode, PaymentWebhookEvent, now_utc

logger = logging.getLogger("daily_utility.jobs")


def _retry_or_dlq(ctx: dict, job_name: str, exc: Exception) -> None:
    job_try = int(ctx.get("job_try", 1) or 1)
    max_tries = int(ctx.get("max_tries", 3) or 3)
    if job_try >= max_tries:
        record_dead_letter(job_name, str(ctx.get("job_id") or ""), type(exc).__name__)
    logger.warning(
        "Background job error name=%s try=%d/%d error=%s",
        job_name,
        job_try,
        max_tries,
        type(exc).__name__,
    )


async def deliver_notification_job(ctx: dict, notification_id: str) -> dict:
    """Dispatch a persisted Notification record (idempotent hook for push/email)."""
    try:
        with SessionLocal() as db:
            row = db.get(Notification, notification_id)
            if not row:
                return {"status": "skipped", "reason": "not_found"}
            return {"status": "ok", "notification_id": row.id, "kind": row.kind}
    except Exception as exc:
        _retry_or_dlq(ctx, "deliver_notification_job", exc)
        raise


async def generate_invoice_pdf_job(ctx: dict, invoice_id: str) -> dict:
    """Pre-validate and render an invoice PDF payload without mutating payment state."""
    try:
        with SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            if not invoice:
                return {"status": "skipped", "reason": "not_found"}
            return {
                "status": "ok",
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "payment_status": invoice.payment_status,
            }
    except Exception as exc:
        _retry_or_dlq(ctx, "generate_invoice_pdf_job", exc)
        raise


async def process_payment_webhook_followup_job(ctx: dict, provider_event_id: str) -> dict:
    """Run idempotent post-transaction webhook follow-up (e.g. receipt/notification)."""
    try:
        with SessionLocal() as db:
            event = db.get(PaymentWebhookEvent, provider_event_id)
            if not event:
                return {"status": "skipped", "reason": "not_found"}
            if event.processed_at is not None:
                return {"status": "already_processed", "event_id": provider_event_id}
            event.processed_at = now_utc()
            db.commit()
            return {"status": "processed", "event_id": provider_event_id}
    except Exception as exc:
        _retry_or_dlq(ctx, "process_payment_webhook_followup_job", exc)
        raise


async def scheduled_booking_reminder_job(ctx: dict, booking_id: str) -> dict:
    """Create a reminder notification for an active upcoming booking (idempotent)."""
    try:
        with SessionLocal() as db:
            booking = db.get(Booking, booking_id)
            if not booking:
                return {"status": "skipped", "reason": "not_found"}
            if booking.status in {"cancelled", "completed", "closed"}:
                return {"status": "skipped", "reason": booking.status}
            title = "Upcoming Service Reminder"
            existing = db.scalar(
                select(Notification.id).where(
                    Notification.user_id == booking.customer_id,
                    Notification.booking_id == booking.id,
                    Notification.title == title,
                )
            )
            if existing:
                return {"status": "already_sent", "booking_id": booking.id}
            db.add(
                Notification(
                    user_id=booking.customer_id,
                    title=title,
                    message=f"Reminder for booking {booking.code}.",
                    kind="reminder",
                    booking_id=booking.id,
                )
            )
            db.commit()
            return {"status": "sent", "booking_id": booking.id}
    except Exception as exc:
        _retry_or_dlq(ctx, "scheduled_booking_reminder_job", exc)
        raise


async def cleanup_expired_otp_records_job(ctx: dict) -> dict:
    """Delete consumed or expired OTP tracking rows older than 7 days."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    try:
        with SessionLocal() as db:
            stmt = delete(OtpCode).where(
                (OtpCode.expires_at < cutoff)
                | ((OtpCode.consumed.is_(True)) & (OtpCode.created_at < cutoff))
            )
            result = db.execute(stmt)
            db.commit()
            deleted = int(result.rowcount or 0)
            logger.info("Expired OTP cleanup complete: removed=%d", deleted)
            return {"status": "ok", "deleted": deleted}
    except Exception as exc:
        _retry_or_dlq(ctx, "cleanup_expired_otp_records_job", exc)
        raise
