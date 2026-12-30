from decimal import Decimal
from io import BytesIO
from fastapi import APIRouter, BackgroundTasks
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import (
    _booking_billing_totals,
    _event,
    _get_booking,
    _notify,
    _notify_agency,
)
from app.schemas import InvoicePlatformFeeUpdate

router = APIRouter()


def _invoice_data(invoice: Invoice, booking: Booking, db: Session) -> dict:
    service = db.get(Service, booking.service_id)
    customer = db.get(User, booking.customer_id)
    worker = db.get(User, booking.worker_id) if booking.worker_id else None
    fee_int = int(Decimal(str(invoice.platform_fee_amount or 0)).quantize(Decimal("1")))
    paid_at = invoice.paid_at or booking.payment_confirmed_at
    return {
        "id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "booking_id": booking.code,
        "booking_uuid": booking.id,
        "customer": customer.name if customer else "",
        "customer_mobile": customer.mobile if customer else "",
        "customer_email": customer.email if customer else "",
        "worker": worker.name if worker else "",
        "worker_mobile": worker.mobile if worker else "",
        "service": service.name if service else "",
        "category": service.category if service else "",
        "address": booking.address,
        "service_date": booking.scheduled_at,
        "base_amount": float(invoice.base_amount),
        "approved_addons": invoice.approved_addons,
        "platform_fee_amount": fee_int,
        "platform_fee_set_at": invoice.platform_fee_set_at or booking.platform_fee_saved_at,
        "platform_fee_confirmed_at": booking.platform_fee_confirmed_at,
        "total_amount": float(invoice.total_amount),
        "payment_status": invoice.payment_status,
        "payment_method": invoice.payment_method or booking.payment_method,
        "paid_at": paid_at,
        "payment_confirmed_at": paid_at,
        "invoice_status": "generated",
        "created_at": invoice.created_at,
    }


def _draft_billing_summary(booking: Booking, db: Session) -> dict:
    service = db.get(Service, booking.service_id)
    customer = db.get(User, booking.customer_id)
    worker = db.get(User, booking.worker_id) if booking.worker_id else None
    base, approved, _addons, fee_val, total_payable = _booking_billing_totals(db, booking)
    return {
        "id": None,
        "invoice_number": None,
        "booking_id": booking.code,
        "booking_uuid": booking.id,
        "customer": customer.name if customer else "",
        "customer_mobile": customer.mobile if customer else "",
        "customer_email": customer.email if customer else "",
        "worker": worker.name if worker else "",
        "worker_mobile": worker.mobile if worker else "",
        "service": service.name if service else "",
        "category": service.category if service else "",
        "address": booking.address,
        "service_date": booking.scheduled_at,
        "base_amount": float(base),
        "approved_addons": approved,
        "platform_fee_amount": fee_val if fee_val is not None else 0,
        "platform_fee_set_at": booking.platform_fee_saved_at,
        "platform_fee_confirmed_at": booking.platform_fee_confirmed_at,
        "total_amount": float(total_payable),
        "payment_status": booking.payment_status or "not_initiated",
        "payment_method": booking.payment_method,
        "paid_at": booking.payment_confirmed_at,
        "payment_confirmed_at": booking.payment_confirmed_at,
        "invoice_status": "not_generated",
        "created_at": booking.updated_at,
    }


def _require_final_paid_invoice(db: Session, booking: Booking) -> Invoice:
    invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
    if not invoice or invoice.payment_status not in {"paid", "partially_refunded", "refunded"}:
        raise HTTPException(
            status_code=404,
            detail="Final invoice is available only after payment is confirmed.",
        )
    return invoice


@router.get(f"{settings.api_prefix}/invoices/{{booking_id}}")
def get_invoice(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    booking = _get_booking(db, booking_id, user)
    invoice = _require_final_paid_invoice(db, booking)
    return _invoice_data(invoice, booking, db)


@router.patch(f"{settings.api_prefix}/invoices/{{booking_id}}/platform-fee")
def set_invoice_platform_fee(
    booking_id: str,
    payload: InvoicePlatformFeeUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles("worker")),
):
    if actor.role != "worker":
        raise HTTPException(status_code=403, detail="Only the assigned worker can set the platform fee")
    booking = _get_booking(db, booking_id, actor)
    booking = db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update())
    if booking.worker_id != actor.id:
        raise HTTPException(status_code=403, detail="Only the assigned worker can set the platform fee")
    if booking.status not in {"completed", "closed"}:
        raise HTTPException(status_code=409, detail="Platform fee can only be set after the booking is marked as completed")

    existing_invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id).with_for_update())
    if (
        booking.payment_status in {"paid", "partially_refunded", "refunded"}
        or (existing_invoice and existing_invoice.payment_status in {"paid", "partially_refunded", "refunded"})
    ):
        raise HTTPException(status_code=409, detail="Cannot modify platform fee on a paid or refunded booking")

    payment_order = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id).with_for_update())
    if payment_order:
        if payment_order.status in {"paid", "partially_refunded", "refunded"}:
            raise HTTPException(status_code=409, detail="Cannot modify platform fee after online payment has been captured")
        db.delete(payment_order)
        db.flush()

    fee = int(payload.platform_fee)
    previous_fee = int(booking.platform_fee_amount or 0)
    is_update = booking.platform_fee_saved_at is not None
    saved_ts = now_utc()

    booking.platform_fee_amount = fee
    booking.platform_fee_saved_at = saved_ts
    booking.platform_fee_saved_by = actor.id
    booking.platform_fee_confirmed_at = saved_ts
    booking.platform_fee_confirmed_by = actor.id
    if booking.payment_status in {"pending", "processing", "failed"}:
        booking.payment_status = "not_initiated"
        booking.payment_method = None

    _base, _approved, _addons, _fee_val, new_total = _booking_billing_totals(db, booking)
    action_label = "updated" if is_update else "added"
    _event(
        db,
        booking,
        actor,
        "platform_fee_updated" if is_update else "platform_fee_added",
        booking.status,
        booking.status,
        f"Platform fee ₹{fee:,} {action_label} by worker (previous ₹{previous_fee:,}); total payable ₹{new_total:,.0f}",
    )
    _notify_agency(
        db,
        f"Platform fee {action_label} by worker",
        f"Worker {action_label} platform fee ₹{fee:,} for {booking.code}. Total payable ₹{new_total:,.0f}.",
        "payment",
        booking.id,
    )
    db.commit()
    db.refresh(booking)
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _draft_billing_summary(booking, db)


@router.get(f"{settings.api_prefix}/invoices/{{booking_id}}/pdf")
def invoice_pdf(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    data = get_invoice(booking_id, db, user)
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=20 * mm, leftMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm)
    styles = getSampleStyleSheet()
    story = [Paragraph("Daily Utility | Final E-Bill", styles["Title"]), Spacer(1, 8 * mm)]
    customer_line = data["customer"] + (f" ({data['customer_mobile']})" if data.get("customer_mobile") else "")
    worker_line = data["worker"] + (f" ({data['worker_mobile']})" if data.get("worker_mobile") else "")
    paid_at_str = str(data.get("paid_at") or data["created_at"])[:19].replace("T", " ")
    info = [
        ["Invoice", data["invoice_number"], "Booking", data["booking_id"]],
        ["Customer", customer_line, "Professional", worker_line],
        ["Service", data["service"], "Payment", data["payment_status"].upper()],
        ["Method", (data.get("payment_method") or "-").upper(), "Paid At", paid_at_str],
        ["Address", data["address"], "Service Date", str(data["service_date"])[:16]],
    ]
    story.append(Table(info, colWidths=[24 * mm, 56 * mm, 24 * mm, 56 * mm], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f8f6")),
        ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#08796d")),
        ("TEXTCOLOR", (2, 0), (2, -1), colors.HexColor("#08796d")),
        ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#dce9e6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("PADDING", (0, 0), (-1, -1), 8),
    ])))
    story += [Spacer(1, 8 * mm), Paragraph("Service charges", styles["Heading2"])]
    charges = [["Description", "Amount"], ["Base service", f"INR {data['base_amount']:,.2f}"]]
    for addon in data["approved_addons"]:
        charges.append([addon["description"], f"INR {addon['amount']:,.2f}"])
    charges.append(["Platform fee", f"INR {int(data['platform_fee_amount']):,}"])
    charges.append(["Total payable", f"INR {data['total_amount']:,.2f}"])
    story.append(Table(charges, colWidths=[130 * mm, 30 * mm], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#08796d")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e6f7f3")),
        ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#dce9e6")),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"), ("PADDING", (0, 0), (-1, -1), 8),
    ])))
    payment_method = (data.get("payment_method") or "NOT RECORDED").upper()
    story += [Spacer(1, 7 * mm), Paragraph(f"Payment status: {data['payment_status'].upper()} · Method: {payment_method} · Paid: {paid_at_str}", styles["Normal"])]
    document.build(story)
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={data['invoice_number']}.pdf"})
