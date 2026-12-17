from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data

router = APIRouter()

@router.get(f"{settings.api_prefix}/invoices/{{booking_id}}")
def get_invoice(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    booking = _get_booking(db, booking_id, user)
    invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
    if not invoice:
        raise HTTPException(status_code=404, detail="Final invoice is not available until the service is complete")
    service = db.get(Service, booking.service_id)
    customer = db.get(User, booking.customer_id)
    worker = db.get(User, booking.worker_id) if booking.worker_id else None
    return {"id": invoice.id, "invoice_number": invoice.invoice_number, "booking_id": booking.code, "customer": customer.name if customer else "", "worker": worker.name if worker else "", "service": service.name if service else "", "category": service.category if service else "", "address": booking.address, "service_date": booking.scheduled_at, "base_amount": float(invoice.base_amount), "approved_addons": invoice.approved_addons, "platform_fee_amount": 0.0, "total_amount": float(invoice.total_amount), "payment_status": invoice.payment_status, "payment_method": invoice.payment_method, "created_at": invoice.created_at}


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
    info = [
        ["Invoice", data["invoice_number"], "Booking", data["booking_id"]],
        ["Customer", data["customer"], "Professional", data["worker"]],
        ["Service", data["service"], "Payment", data["payment_status"].upper()],
        ["Address", data["address"], "Date", str(data["service_date"])[:16]],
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
    charges.append(["Platform fee", f"INR {data['platform_fee_amount']:,.2f}"])
    charges.append(["Total", f"INR {data['total_amount']:,.2f}"])
    story.append(Table(charges, colWidths=[130 * mm, 30 * mm], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#08796d")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e6f7f3")),
        ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#dce9e6")),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"), ("PADDING", (0, 0), (-1, -1), 8),
    ])))
    payment_method = data["payment_method"].upper() if data["payment_method"] else "NOT RECORDED"
    story += [Spacer(1, 7 * mm), Paragraph(f"Payment status: {data['payment_status'].upper()} · Method: {payment_method}.", styles["Normal"])]
    document.build(story)
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={data['invoice_number']}.pdf"})
