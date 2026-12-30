import hashlib
import hmac
import json
import logging
import re
from decimal import Decimal
from uuid import uuid4

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import (
    _booking_billing_totals,
    _event,
    _get_booking,
    _issue_invoice,
    _notify,
    _notify_agency,
)
from app.schemas import PaymentFailureRequest, PaymentVerification, RefundCreate

router = APIRouter()
logger = logging.getLogger(__name__)
RAZORPAY_API = "https://api.razorpay.com/v1"


def _checkout_data(payment_order: PaymentOrder, key_id: str, receipt_number: str, user: User) -> dict:
    return {
        "key_id": key_id,
        "order_id": payment_order.provider_order_id,
        "amount": payment_order.amount_paise,
        "currency": payment_order.currency,
        "invoice_number": receipt_number,
        "prefill": {"name": user.name, "email": user.email or "", "contact": user.mobile},
    }


def _ensure_ready_for_customer_payment(db: Session, booking: Booking) -> tuple[Decimal, Decimal]:
    if booking.status not in {"completed", "closed"}:
        raise HTTPException(status_code=409, detail="Payments open only after the service is completed")
    if booking.platform_fee_saved_at is None or booking.platform_fee_amount is None:
        raise HTTPException(status_code=409, detail="Admin must enter and save the platform fee before payment")
    if booking.platform_fee_confirmed_at is None:
        raise HTTPException(status_code=409, detail="Worker must confirm the platform fee before payment")

    existing_invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
    if booking.payment_status in {"paid", "partially_refunded", "refunded"} or (
        existing_invoice and existing_invoice.payment_status in {"paid", "partially_refunded", "refunded"}
    ):
        raise HTTPException(status_code=409, detail="This booking has already been paid")

    base, _approved, addons, _fee_val, total_payable = _booking_billing_totals(db, booking)
    if total_payable <= 0:
        raise HTTPException(status_code=409, detail="This booking does not require payment")
    return base + addons, total_payable


def _finalize_online_payment(
    db: Session,
    booking: Booking,
    payment_order: PaymentOrder,
    provider_payment_id: str,
    actor: User | None = None,
) -> Invoice:
    paid_at = booking.payment_confirmed_at or now_utc()
    if booking.payment_method == "cash" and booking.payment_status in {"paid", "partially_refunded", "refunded"}:
        raise HTTPException(status_code=409, detail="Booking has already been paid in cash")
    already_paid = booking.payment_status in {"paid", "partially_refunded", "refunded"} and payment_order.status == "paid"
    payment_order.status = "paid"
    payment_order.provider_payment_id = provider_payment_id
    booking.payment_method = "online"
    booking.payment_status = "paid"
    if not booking.payment_confirmed_at:
        booking.payment_confirmed_at = paid_at
    invoice = _issue_invoice(
        db,
        booking,
        payment_method="online",
        paid_at=booking.payment_confirmed_at,
        confirmed_by=None,
    )
    if not already_paid:
        _event(
            db,
            booking,
            actor,
            "online_payment_verified",
            booking.status,
            booking.status,
            f"Online payment ₹{invoice.total_amount:,.0f} verified; invoice {invoice.invoice_number} generated",
        )
        _notify(
            db,
            booking.worker_id,
            "Payment Received",
            f"Online payment of ₹{invoice.total_amount:,.0f} verified for {booking.code}.",
            "payment",
            booking.id,
        )
        _notify_agency(
            db,
            "Online payment verified",
            f"Online payment of ₹{invoice.total_amount:,.0f} verified for {booking.code}. Invoice {invoice.invoice_number} generated.",
            "payment",
            booking.id,
        )
    return invoice


def _update_refund_totals(db: Session, payment_order: PaymentOrder) -> None:
    refunded_paise = sum(
        db.scalars(
            select(PaymentRefund.amount_paise).where(
                PaymentRefund.payment_order_id == payment_order.id,
                PaymentRefund.status == "processed",
            )
        ).all()
    )
    invoice = db.scalar(select(Invoice).where(Invoice.booking_id == payment_order.booking_id))
    booking = db.get(Booking, payment_order.booking_id)
    if not invoice:
        raise HTTPException(status_code=409, detail="Invoice not found for payment")
    if refunded_paise >= payment_order.amount_paise:
        payment_order.status = "refunded"
        invoice.payment_status = "refunded"
        if booking:
            booking.payment_status = "refunded"
    elif refunded_paise > 0:
        payment_order.status = "partially_refunded"
        invoice.payment_status = "partially_refunded"
        if booking:
            booking.payment_status = "partially_refunded"
    else:
        payment_order.status = "paid"
        invoice.payment_status = "paid"
        if booking:
            booking.payment_status = "paid"


def _refund_data(refund: PaymentRefund) -> dict:
    return {
        "id": refund.id,
        "amount_paise": refund.amount_paise,
        "status": refund.status,
        "reason": refund.reason,
        "created_at": refund.created_at,
    }


@router.post(f"{settings.api_prefix}/payments/orders/{{booking_id}}")
def create_payment_order(
    booking_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer")),
):
    if not settings.razorpay_payments_enabled:
        raise HTTPException(status_code=503, detail="Online payments are not configured")
    if settings.razorpay_key_id.startswith("rzp_live_") and not settings.razorpay_live_payments_enabled:
        raise HTTPException(status_code=503, detail="Live payments are disabled")

    booking = _get_booking(db, booking_id, user)
    booking = db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update())
    if not booking or booking.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Booking not found")

    _service_amt, total_payable = _ensure_ready_for_customer_payment(db, booking)
    amount_paise = int((total_payable * 100).quantize(Decimal("1")))
    receipt_number = f"INV-{booking.code.replace('WC-', '')}"

    payment_order = db.scalar(
        select(PaymentOrder).where(PaymentOrder.booking_id == booking.id).with_for_update()
    )
    if payment_order:
        if payment_order.status == "paid":
            raise HTTPException(status_code=409, detail="This booking has already been paid")
        if payment_order.status == "created" and payment_order.amount_paise == amount_paise:
            booking.payment_method = "online"
            booking.payment_status = "processing"
            db.commit()
            background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
            return _checkout_data(payment_order, settings.razorpay_key_id, receipt_number, user)
        db.delete(payment_order)
        db.flush()

    try:
        response = httpx.post(
            f"{RAZORPAY_API}/orders",
            auth=(settings.razorpay_key_id, settings.razorpay_key_secret),
            json={
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt_number[:40],
                "notes": {"booking_id": booking.id, "booking_code": booking.code},
            },
            timeout=15,
        )
        response.raise_for_status()
        provider_order = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.exception("Razorpay order creation failed")
        raise HTTPException(status_code=502, detail="The payment provider could not create an order") from exc

    if (
        not isinstance(provider_order, dict)
        or not provider_order.get("id")
        or provider_order.get("amount") != amount_paise
        or provider_order.get("currency") != "INR"
    ):
        logger.error("Razorpay returned an invalid order response")
        raise HTTPException(status_code=502, detail="The payment provider returned an invalid order")

    payment_order = PaymentOrder(
        booking_id=booking.id,
        provider_order_id=provider_order["id"],
        amount_paise=amount_paise,
        currency="INR",
        status="created",
    )
    db.add(payment_order)
    booking.payment_method = "online"
    booking.payment_status = "processing"
    _event(
        db,
        booking,
        user,
        "online_payment_initiated",
        booking.status,
        booking.status,
        f"Online Razorpay checkout started for ₹{total_payable:,.0f}",
    )
    db.commit()
    db.refresh(payment_order)
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _checkout_data(payment_order, settings.razorpay_key_id, receipt_number, user)


@router.post(f"{settings.api_prefix}/payments/verify")
def verify_payment(
    payload: PaymentVerification,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer")),
):
    if not settings.razorpay_key_secret:
        raise HTTPException(status_code=503, detail="Payment verification is not configured")
    booking = _get_booking(db, payload.booking_id, user)
    booking = db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update())
    if not booking or booking.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    payment_order = db.scalar(
        select(PaymentOrder)
        .where(
            PaymentOrder.booking_id == booking.id,
            PaymentOrder.provider_order_id == payload.razorpay_order_id,
        )
        .with_for_update()
    )
    if not payment_order:
        raise HTTPException(status_code=404, detail="Payment order not found")

    signature_body = f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}".encode()
    expected_signature = hmac.new(
        settings.razorpay_key_secret.encode(), signature_body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected_signature, payload.razorpay_signature):
        if payment_order.status != "paid" and booking.payment_status not in {"paid", "partially_refunded", "refunded"}:
            payment_order.status = "failed"
            booking.payment_method = "online"
            booking.payment_status = "failed"
            _event(db, booking, user, "online_payment_failed", booking.status, booking.status, "Razorpay signature verification failed")
            db.commit()
            background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
        raise HTTPException(status_code=400, detail="Payment signature is invalid")

    invoice = _finalize_online_payment(db, booking, payment_order, payload.razorpay_payment_id, actor=user)
    db.commit()
    db.refresh(invoice)
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {
        "status": payment_order.status,
        "payment_status": booking.payment_status,
        "payment_method": booking.payment_method,
        "payment_confirmed_at": booking.payment_confirmed_at,
        "invoice_status": "generated",
        "invoice_number": invoice.invoice_number,
    }


@router.post(f"{settings.api_prefix}/payments/{{booking_id}}/fail")
def mark_online_payment_failed(
    booking_id: str,
    payload: PaymentFailureRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer")),
):
    booking = _get_booking(db, booking_id, user)
    booking = db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update())
    if not booking or booking.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.payment_status in {"paid", "partially_refunded", "refunded"}:
        return {"status": "paid", "payment_status": booking.payment_status, "invoice_status": "generated"}

    payment_order = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id).with_for_update())
    if payment_order and payment_order.status == "paid":
        return {"status": "paid", "payment_status": booking.payment_status, "invoice_status": "generated"}
    if payment_order and (not payload.razorpay_order_id or payment_order.provider_order_id == payload.razorpay_order_id):
        payment_order.status = "failed"
    booking.payment_method = "online"
    booking.payment_status = "failed"
    _event(db, booking, user, "online_payment_failed", booking.status, booking.status, payload.reason.strip() or "Online payment failed")
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {"status": "failed", "payment_status": "failed", "payment_method": "online", "invoice_status": "not_generated"}


@router.get(f"{settings.api_prefix}/payments/{{booking_id}}")
def get_payment_status(
    booking_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role not in {"customer", "worker", "agency"}:
        raise HTTPException(status_code=403, detail="Unauthorized role")
    booking = _get_booking(db, booking_id, user)
    invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
    payment_order = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id))
    has_final_invoice = invoice is not None and invoice.payment_status in {"paid", "partially_refunded", "refunded"}
    return {
        "status": payment_order.status if payment_order else (booking.payment_status or "not_initiated"),
        "payment_status": invoice.payment_status if has_final_invoice else (booking.payment_status or "not_initiated"),
        "payment_method": (invoice.payment_method if has_final_invoice and invoice.payment_method else booking.payment_method),
        "payment_confirmed_at": (invoice.paid_at if has_final_invoice and invoice.paid_at else booking.payment_confirmed_at),
        "platform_fee_amount": int(booking.platform_fee_amount) if booking.platform_fee_amount is not None else None,
        "platform_fee_saved_at": booking.platform_fee_saved_at,
        "platform_fee_confirmed": booking.platform_fee_confirmed_at is not None,
        "platform_fee_confirmed_at": booking.platform_fee_confirmed_at,
        "invoice_status": "generated" if has_final_invoice else "not_generated",
        "invoice_number": invoice.invoice_number if has_final_invoice else None,
        "currency": payment_order.currency if payment_order else "INR",
    }


@router.post(f"{settings.api_prefix}/payments/{{booking_id}}/cash/select")
def select_cash_payment(
    booking_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer")),
):
    booking = _get_booking(db, booking_id, user)
    booking = db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update())
    if not booking or booking.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    _service_amt, total_payable = _ensure_ready_for_customer_payment(db, booking)

    payment_order = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id).with_for_update())
    if payment_order and payment_order.status == "paid":
        raise HTTPException(status_code=409, detail="Online payment has already been verified")

    already_pending_cash = booking.payment_method == "cash" and booking.payment_status == "pending"
    booking.payment_method = "cash"
    booking.payment_status = "pending"
    if not already_pending_cash:
        _event(
            db,
            booking,
            user,
            "cash_selected",
            booking.status,
            booking.status,
            f"Customer selected Cash payment (₹{total_payable:,.0f}); awaiting worker confirmation",
        )
        _notify(
            db,
            booking.worker_id,
            "Cash payment pending confirmation",
            f"Customer selected Cash (₹{total_payable:,.0f}) for {booking.code}. Click Payment Received after collecting cash.",
            "payment",
            booking.id,
        )
        _notify_agency(
            db,
            "Customer selected Cash payment",
            f"Customer selected Cash (₹{total_payable:,.0f}) for {booking.code}. Awaiting worker receipt confirmation.",
            "payment",
            booking.id,
        )
    db.commit()
    db.refresh(booking)
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {
        "payment_status": booking.payment_status,
        "payment_method": booking.payment_method,
        "invoice_status": "not_generated",
    }


@router.post(f"{settings.api_prefix}/payments/{{booking_id}}/cash/receive")
def worker_confirm_cash_received(
    booking_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles("worker")),
):
    booking = db.scalar(
        select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update()
    )
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.worker_id != worker.id:
        raise HTTPException(status_code=403, detail="Only the assigned worker can confirm cash receipt")
    if booking.status not in {"completed", "closed"}:
        raise HTTPException(status_code=409, detail="Cash receipt can only be confirmed after service completion")
    if booking.platform_fee_saved_at is None or booking.platform_fee_amount is None:
        raise HTTPException(status_code=409, detail="Admin must enter and save the platform fee first")
    if booking.platform_fee_confirmed_at is None:
        raise HTTPException(status_code=409, detail="Confirm the platform fee before confirming payment received")

    if booking.payment_method == "online":
        raise HTTPException(status_code=409, detail="Workers cannot manually mark online payments as paid")
    if booking.payment_method != "cash":
        raise HTTPException(status_code=409, detail="Customer has not selected Cash payment yet")

    existing_invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id).with_for_update())
    if booking.payment_status in {"paid", "partially_refunded", "refunded"} and existing_invoice:
        return {
            "payment_status": existing_invoice.payment_status,
            "payment_method": existing_invoice.payment_method or "cash",
            "payment_confirmed_at": existing_invoice.paid_at or booking.payment_confirmed_at,
            "invoice_status": "generated",
            "invoice_number": existing_invoice.invoice_number,
        }
    if booking.payment_status != "pending":
        raise HTTPException(status_code=409, detail="Cash payment is not pending confirmation")

    payment_order = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id).with_for_update())
    if payment_order:
        if payment_order.status == "paid":
            raise HTTPException(status_code=409, detail="Online payment has already been verified")
        db.delete(payment_order)
        db.flush()

    confirmed_at = now_utc()
    booking.payment_method = "cash"
    booking.payment_status = "paid"
    booking.payment_confirmed_at = confirmed_at
    booking.payment_confirmed_by = worker.id
    invoice = _issue_invoice(
        db,
        booking,
        payment_method="cash",
        paid_at=confirmed_at,
        confirmed_by=worker.id,
    )
    _event(
        db,
        booking,
        worker,
        "cash_payment_received",
        booking.status,
        booking.status,
        f"Worker confirmed cash payment ₹{invoice.total_amount:,.0f} received; invoice {invoice.invoice_number} generated",
    )
    _notify_agency(
        db,
        "Cash payment received",
        f"Worker confirmed cash payment ₹{invoice.total_amount:,.0f} for {booking.code}. Invoice {invoice.invoice_number} generated.",
        "payment",
        booking.id,
    )
    db.commit()
    db.refresh(invoice)
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {
        "payment_status": booking.payment_status,
        "payment_method": booking.payment_method,
        "payment_confirmed_at": booking.payment_confirmed_at,
        "invoice_status": "generated",
        "invoice_number": invoice.invoice_number,
    }


@router.post(f"{settings.api_prefix}/payments/{{booking_id}}/cash/confirm")
def confirm_cash_payment(
    booking_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer")),
):
    raise HTTPException(
        status_code=409,
        detail="Select Cash payment and wait for the assigned worker to confirm Payment Received.",
    )


@router.get(f"{settings.api_prefix}/payments/{{booking_id}}/refunds")
def list_payment_refunds(
    booking_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agency")),
):
    booking = _get_booking(db, booking_id, user)
    payment_order = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id))
    if not payment_order:
        return []
    refunds = db.scalars(
        select(PaymentRefund)
        .where(PaymentRefund.payment_order_id == payment_order.id)
        .order_by(PaymentRefund.created_at.desc())
    ).all()
    return [_refund_data(refund) for refund in refunds]


@router.post(f"{settings.api_prefix}/payments/{{booking_id}}/refunds")
def create_payment_refund(
    booking_id: str,
    payload: RefundCreate,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agency")),
):
    if not settings.razorpay_payments_enabled:
        raise HTTPException(status_code=503, detail="Online payments are not configured")
    if settings.razorpay_key_id.startswith("rzp_live_") and not settings.razorpay_live_payments_enabled:
        raise HTTPException(status_code=503, detail="Live payments are disabled")
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,80}", idempotency_key):
        raise HTTPException(status_code=400, detail="Idempotency-Key must be 10-80 letters, numbers, hyphens, or underscores")

    booking = _get_booking(db, booking_id, user)
    payment_order = db.scalar(
        select(PaymentOrder).where(PaymentOrder.booking_id == booking.id).with_for_update()
    )
    if not payment_order or payment_order.status not in {"paid", "partially_refunded"}:
        raise HTTPException(status_code=409, detail="Only captured, non-refunded payments can be refunded")
    if not payment_order.provider_payment_id:
        raise HTTPException(status_code=409, detail="Captured payment ID is not available yet")

    refund = db.scalar(
        select(PaymentRefund).where(PaymentRefund.idempotency_key == idempotency_key)
    )
    if refund:
        if (
            refund.payment_order_id != payment_order.id
            or refund.reason != payload.reason
            or refund.request_amount_paise != payload.amount_paise
        ):
            raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different refund")
        if refund.status == "failed":
            raise HTTPException(status_code=409, detail="This refund request failed; use a new Idempotency-Key to retry")
        if refund.provider_refund_id:
            return _refund_data(refund)
    else:
        previous_refunds = db.scalars(
            select(PaymentRefund).where(
                PaymentRefund.payment_order_id == payment_order.id,
                PaymentRefund.status != "failed",
            )
        ).all()
        if any(item.status == "pending" for item in previous_refunds):
            raise HTTPException(status_code=409, detail="A refund is awaiting provider confirmation")
        remaining_paise = payment_order.amount_paise - sum(item.amount_paise for item in previous_refunds)
        amount_paise = payload.amount_paise if payload.amount_paise is not None else remaining_paise
        if amount_paise < 100:
            raise HTTPException(status_code=409, detail="Refund amount must be at least ₹1.00")
        if amount_paise > remaining_paise:
            raise HTTPException(status_code=409, detail="Refund exceeds the remaining refundable balance")
        refund_id = str(uuid4())
        refund = PaymentRefund(
            id=refund_id,
            payment_order_id=payment_order.id,
            initiated_by=user.id,
            idempotency_key=idempotency_key,
            receipt=refund_id,
            request_amount_paise=payload.amount_paise,
            amount_paise=amount_paise,
            status="pending",
            reason=payload.reason,
        )
        db.add(refund)
        db.commit()
        db.refresh(refund)

    try:
        response = httpx.post(
            f"{RAZORPAY_API}/payments/{payment_order.provider_payment_id}/refund",
            auth=(settings.razorpay_key_id, settings.razorpay_key_secret),
            headers={"X-Refund-Idempotency": idempotency_key},
            json={
                "amount": refund.amount_paise,
                "speed": "normal",
                "receipt": refund.receipt,
                "notes": {"reason": refund.reason, "booking_id": booking.id},
            },
            timeout=15,
        )
        response.raise_for_status()
        provider_refund = response.json()
    except httpx.HTTPStatusError as exc:
        if 400 <= exc.response.status_code < 500 and exc.response.status_code != 409:
            refund.status = "failed"
            db.commit()
            logger.warning("Razorpay rejected refund request with status %s", exc.response.status_code)
            raise HTTPException(status_code=422, detail="The payment provider rejected this refund request") from exc
        logger.exception("Razorpay refund response is uncertain; retry with the same idempotency key")
        raise HTTPException(status_code=502, detail="Refund status is pending provider confirmation; retry with the same Idempotency-Key") from exc
    except (httpx.HTTPError, ValueError) as exc:
        logger.exception("Razorpay refund response is uncertain; retry with the same idempotency key")
        raise HTTPException(status_code=502, detail="Refund status is pending provider confirmation; retry with the same Idempotency-Key") from exc

    if (
        not isinstance(provider_refund, dict)
        or not provider_refund.get("id")
        or provider_refund.get("payment_id") != payment_order.provider_payment_id
        or provider_refund.get("amount") != refund.amount_paise
        or provider_refund.get("currency") != payment_order.currency
    ):
        logger.error("Razorpay returned an invalid refund response")
        raise HTTPException(status_code=502, detail="The payment provider returned an invalid refund")
    db.refresh(refund)
    if refund.provider_refund_id and refund.provider_refund_id != provider_refund["id"]:
        logger.error("Razorpay refund ID conflicts with the recorded refund")
        raise HTTPException(status_code=502, detail="The payment provider returned a conflicting refund")
    if refund.status not in {"processed", "failed"}:
        refund.provider_refund_id = provider_refund["id"]
        refund.status = provider_refund["status"] if provider_refund.get("status") in {"processed", "failed"} else "pending"
        if refund.status == "processed":
            _update_refund_totals(db, payment_order)
    db.commit()
    db.refresh(refund)
    return _refund_data(refund)


@router.post(f"{settings.api_prefix}/payments/razorpay/webhook")
async def razorpay_webhook(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    if not settings.razorpay_webhook_secret:
        raise HTTPException(status_code=503, detail="Payment webhook verification is not configured")
    raw_body = await request.body()
    if len(raw_body) > 1_000_000:
        raise HTTPException(status_code=413, detail="Webhook payload is too large")
    supplied_signature = request.headers.get("x-razorpay-signature", "")
    event_id = request.headers.get("x-razorpay-event-id", "")
    expected_signature = hmac.new(
        settings.razorpay_webhook_secret.encode(), raw_body, hashlib.sha256
    ).hexdigest()
    if not supplied_signature or not hmac.compare_digest(expected_signature, supplied_signature):
        raise HTTPException(status_code=400, detail="Webhook signature is invalid")
    if not event_id or len(event_id) > 128:
        raise HTTPException(status_code=400, detail="Webhook event ID is missing or invalid")
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Webhook payload is invalid JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("event"), str):
        raise HTTPException(status_code=400, detail="Webhook event type is missing")

    if db.get(PaymentWebhookEvent, event_id):
        return {"status": "duplicate"}
    event = PaymentWebhookEvent(provider_event_id=event_id, event_type=payload["event"])
    db.add(event)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate"}

    notify_booking_id: str | None = None
    if payload["event"] == "payment.captured":
        event_payload = payload.get("payload")
        payment_payload = event_payload.get("payment") if isinstance(event_payload, dict) else None
        payment = payment_payload.get("entity") if isinstance(payment_payload, dict) else None
        if not isinstance(payment, dict):
            raise HTTPException(status_code=400, detail="Captured payment details are incomplete")
        provider_order_id = payment.get("order_id")
        payment_id = payment.get("id")
        if not provider_order_id or not payment_id:
            raise HTTPException(status_code=400, detail="Captured payment details are incomplete")
        payment_order = db.scalar(
            select(PaymentOrder).where(PaymentOrder.provider_order_id == provider_order_id).with_for_update()
        )
        if not payment_order:
            raise HTTPException(status_code=404, detail="Payment order not found")
        if payment.get("amount") != payment_order.amount_paise or payment.get("currency") != payment_order.currency:
            raise HTTPException(status_code=400, detail="Captured amount does not match the invoice")
        booking = db.scalar(select(Booking).where(Booking.id == payment_order.booking_id).with_for_update())
        if not booking:
            raise HTTPException(status_code=404, detail="Booking not found for captured payment")
        _finalize_online_payment(db, booking, payment_order, payment_id)
        notify_booking_id = booking.id

    elif payload["event"] == "payment.failed":
        event_payload = payload.get("payload")
        payment_payload = event_payload.get("payment") if isinstance(event_payload, dict) else None
        payment = payment_payload.get("entity") if isinstance(payment_payload, dict) else None
        provider_order_id = payment.get("order_id") if isinstance(payment, dict) else None
        if provider_order_id:
            payment_order = db.scalar(
                select(PaymentOrder).where(PaymentOrder.provider_order_id == provider_order_id).with_for_update()
            )
            if payment_order and payment_order.status != "paid":
                payment_order.status = "failed"
                booking = db.scalar(select(Booking).where(Booking.id == payment_order.booking_id).with_for_update())
                if booking and booking.payment_status not in {"paid", "partially_refunded", "refunded"}:
                    booking.payment_method = "online"
                    booking.payment_status = "failed"
                    notify_booking_id = booking.id

    elif payload["event"] in {"refund.created", "refund.processed", "refund.failed"}:
        event_payload = payload.get("payload")
        refund_payload = event_payload.get("refund") if isinstance(event_payload, dict) else None
        refund_entity = refund_payload.get("entity") if isinstance(refund_payload, dict) else None
        payment_payload = event_payload.get("payment") if isinstance(event_payload, dict) else None
        payment_entity = payment_payload.get("entity") if isinstance(payment_payload, dict) else None
        if not isinstance(refund_entity, dict) or not isinstance(payment_entity, dict):
            raise HTTPException(status_code=400, detail="Refund event details are incomplete")
        provider_refund_id = refund_entity.get("id")
        receipt = refund_entity.get("receipt")
        payment_id = payment_entity.get("id")
        refund = db.scalar(
            select(PaymentRefund).where(PaymentRefund.provider_refund_id == provider_refund_id)
        ) if provider_refund_id else None
        if not refund and receipt:
            refund = db.scalar(select(PaymentRefund).where(PaymentRefund.receipt == receipt))
        if refund:
            payment_order = db.get(PaymentOrder, refund.payment_order_id)
            if (
                not payment_order
                or payment_order.provider_payment_id != payment_id
                or refund_entity.get("amount") != refund.amount_paise
                or refund_entity.get("currency") != payment_order.currency
            ):
                raise HTTPException(status_code=400, detail="Refund event does not match the recorded payment")
            previous_status = refund.status
            refund.provider_refund_id = provider_refund_id or refund.provider_refund_id
            if payload["event"] == "refund.failed":
                if refund.status != "processed":
                    refund.status = "failed"
            elif payload["event"] == "refund.processed" or refund_entity.get("status") == "processed":
                refund.status = "processed"
                _update_refund_totals(db, payment_order)
            else:
                if refund.status not in {"processed", "failed"}:
                    refund.status = "pending"

    event.processed_at = now_utc()
    db.commit()
    if notify_booking_id:
        background_tasks.add_task(booking_sockets.publish, notify_booking_id, {"type": "booking_update"})
    return {"status": "accepted"}
