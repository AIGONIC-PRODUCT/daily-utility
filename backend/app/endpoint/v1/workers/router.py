from datetime import datetime, timedelta, timezone, tzinfo
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import case
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import (
    _aware,
    _bookings_data,
    _get_setting_float,
    _notify_agency,
    _save_upload_bytes,
    _user_data,
    _validate_uploaded_file,
)
from app.schemas import WorkerBankAccountCreate, WorkerLeaveCreate, WorkerPayoutCreate

router = APIRouter()


def _app_tz() -> tzinfo:
    tz_name = (settings.app_timezone or "Asia/Kolkata").strip() or "Asia/Kolkata"
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if tz_name == "Asia/Kolkata":
            return timezone(timedelta(hours=5, minutes=30))
        return timezone.utc


def _period_bounds(period: Literal["today", "week", "month"], now_local: datetime) -> tuple[datetime, datetime]:
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "today":
        return today_start, today_start + timedelta(days=1)
    if period == "week":
        week_start = today_start - timedelta(days=today_start.weekday())
        return week_start, week_start + timedelta(days=7)
    month_start = today_start.replace(day=1)
    if month_start.month == 12:
        next_month_start = month_start.replace(year=month_start.year + 1, month=1)
    else:
        next_month_start = month_start.replace(month=month_start.month + 1)
    return month_start, next_month_start


def _worker_earnings_summary(
    db: Session,
    worker_id: str,
    period: Literal["today", "week", "month"] = "today",
) -> dict:
    completed_bookings = db.scalars(
        select(Booking).where(Booking.worker_id == worker_id, Booking.status.in_(["completed", "closed"]))
    ).all()
    booking_ids = [b.id for b in completed_bookings]
    paid_invoices = {
        inv.booking_id: inv
        for inv in db.scalars(
            select(Invoice).where(Invoice.booking_id.in_(booking_ids), Invoice.payment_status == "paid")
        ).all()
    } if booking_ids else {}

    tz = _app_tz()
    now_local = now_utc().astimezone(tz)
    today_start, today_end = _period_bounds("today", now_local)
    week_start, week_end = _period_bounds("week", now_local)
    month_start, month_end = _period_bounds("month", now_local)
    period_start, period_end = _period_bounds(period, now_local)

    gross_total = 0.0
    today_total = 0.0
    weekly_total = 0.0
    monthly_total = 0.0
    period_paid_jobs_count = 0

    for booking in completed_bookings:
        inv = paid_invoices.get(booking.id)
        if not inv or inv.payment_status != "paid":
            continue
        amt = float(inv.total_amount)
        gross_total += amt
        paid_source = inv.paid_at or booking.payment_confirmed_at or inv.created_at or booking.scheduled_at
        paid_local = _aware(paid_source).astimezone(tz)
        if today_start <= paid_local < today_end:
            today_total += amt
        if week_start <= paid_local < week_end:
            weekly_total += amt
        if month_start <= paid_local < month_end:
            monthly_total += amt
        if period_start <= paid_local < period_end:
            period_paid_jobs_count += 1

    period_earnings = (
        today_total if period == "today" else weekly_total if period == "week" else monthly_total
    )
    period_earnings = round(period_earnings, 2)
    commission_rate = _get_setting_float(db, "commission_percent", 10.0)
    commission_total = round(period_earnings * (commission_rate / 100.0), 2)
    net_total = round(max(0.0, period_earnings - commission_total), 2)

    all_time_commission = round(gross_total * (commission_rate / 100.0), 2)
    all_time_net = round(max(0.0, gross_total - all_time_commission), 2)

    payouts = db.scalars(
        select(WorkerPayout).where(WorkerPayout.worker_id == worker_id, WorkerPayout.status != "rejected")
    ).all()
    claimed_net = sum(float(p.net_amount) for p in payouts)
    all_time_eligible = round(max(0.0, all_time_net - claimed_net), 2)
    period_claimed_net = sum(
        float(p.net_amount)
        for p in payouts
        if period_start <= _aware(p.created_at).astimezone(tz) < period_end
    )
    pending_payout_amount = round(min(all_time_eligible, max(0.0, net_total - period_claimed_net)), 2)

    return {
        "period": period,
        "period_earnings": period_earnings,
        "gross_earnings": round(gross_total, 2),
        "today_earnings": round(today_total, 2),
        "weekly_earnings": round(weekly_total, 2),
        "monthly_earnings": round(monthly_total, 2),
        "commission_rate": commission_rate,
        "commission_amount": commission_total,
        "net_earnings": net_total,
        "paid_out_or_requested": round(claimed_net, 2),
        "eligible_for_payout": pending_payout_amount,
        "all_time_eligible_for_payout": all_time_eligible,
        "period_paid_jobs_count": period_paid_jobs_count,
        "timezone": settings.app_timezone,
    }


@router.get(f"{settings.api_prefix}/worker/documents")
def worker_documents(db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    rows = db.scalars(
        select(WorkerDocument)
        .where(WorkerDocument.worker_id == worker.id)
        .order_by(
            case((WorkerDocument.doc_kind == "identity", 0), else_=1),
            WorkerDocument.created_at.desc(),
            WorkerDocument.id.asc(),
        )
    ).all()
    return [
        {
            "id": row.id,
            "filename": row.filename,
            "content_type": row.content_type,
            "doc_kind": row.doc_kind,
            "document_type": row.document_type,
            "expiry_date": row.expiry_date,
            "created_at": row.created_at,
        }
        for row in rows
    ]


@router.get(f"{settings.api_prefix}/worker/dashboard")
def worker_dashboard(db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    profile = db.get(WorkerProfile, worker.id)
    offered_ids = select(BookingOffer.booking_id).join(
        WorkerProfile, WorkerProfile.user_id == BookingOffer.worker_id
    ).where(
        BookingOffer.worker_id == worker.id,
        BookingOffer.status == "pending",
        WorkerProfile.verification_status == "Approved",
        WorkerProfile.is_available.is_(True),
    )
    bookings = db.scalars(
        select(Booking)
        .where(or_(Booking.worker_id == worker.id, Booking.id.in_(offered_ids)))
        .order_by(Booking.scheduled_at)
    ).all()
    counts = {state: sum(1 for b in bookings if b.status == state) for state in ["assigned", "accepted", "on_the_way", "arrived", "in_progress", "completed", "closed"]}
    summary = _worker_earnings_summary(db, worker.id)
    review_average = db.scalar(select(func.avg(Review.rating)).where(Review.worker_id == worker.id))
    review_count = db.scalar(select(func.count(Review.id)).where(Review.worker_id == worker.id)) or 0
    return {
        "worker": _user_data(worker, db),
        "verification_status": profile.verification_status if profile else "Pending",
        "rejection_reason": profile.rejection_reason if profile else None,
        "id_document_type": profile.id_document_type if profile else None,
        "id_document_number": profile.id_document_number if profile else None,
        "counts": counts,
        "earnings_completed": summary["gross_earnings"],
        "earnings_summary": summary,
        "average_rating": round(float(review_average), 1) if review_average is not None else None,
        "review_count": review_count,
        "is_available": bool(profile and profile.is_available and profile.verification_status == "Approved"),
        "jobs": _bookings_data(db, bookings, viewer=worker),
    }


@router.post(f"{settings.api_prefix}/worker/document", status_code=201)
async def upload_worker_document(
    file: UploadFile = File(...),
    expiry_date: str | None = Form(default=None),
    doc_kind: str = Form(default="identity"),
    document_type: str | None = Form(default=None),
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles("worker")),
):
    suffix, content_type, content = await _validate_uploaded_file(
        file,
        ALLOWED_DOCUMENT_TYPES,
        "Upload a PDF, JPG or PNG identity document",
        "Identity documents must be 5 MB or smaller",
    )
    parsed_expiry = None
    if expiry_date and expiry_date.strip():
        try:
            parsed_expiry = _aware(datetime.fromisoformat(expiry_date.strip()))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid expiry date format") from exc
    clean_kind = "additional" if doc_kind.strip().lower() == "additional" else "identity"
    clean_type = document_type.strip()[:80] if document_type and document_type.strip() else None
    filename = _save_upload_bytes(worker.id, suffix, content)
    row = WorkerDocument(
        worker_id=worker.id,
        filename=Path(file.filename or filename).name[:255],
        storage_path=filename,
        content_type=content_type,
        doc_kind=clean_kind,
        document_type=clean_type,
        expiry_date=parsed_expiry,
    )
    db.add(row)
    db.commit()
    return {
        "id": row.id,
        "filename": row.filename,
        "content_type": row.content_type,
        "doc_kind": row.doc_kind,
        "document_type": row.document_type,
        "expiry_date": row.expiry_date,
        "created_at": row.created_at,
    }


@router.post(f"{settings.api_prefix}/worker/resubmit")
def resubmit_worker_verification(
    id_document_type: str | None = Form(default=None),
    id_document_number: str | None = Form(default=None),
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles("worker")),
):
    profile = db.get(WorkerProfile, worker.id)
    if not profile:
        raise HTTPException(status_code=404, detail="Worker profile not found")
    if profile.verification_status != "Rejected":
        raise HTTPException(status_code=409, detail="Only rejected applications require resubmission")
    if not db.scalar(select(WorkerDocument.id).where(WorkerDocument.worker_id == worker.id).limit(1)):
        raise HTTPException(status_code=422, detail="Upload at least one valid verification document before resubmitting")
    if id_document_type and id_document_type.strip():
        profile.id_document_type = id_document_type.strip()[:80]
    if id_document_number and id_document_number.strip():
        profile.id_document_number = id_document_number.strip()[:80]
    profile.verification_status = "Pending"
    profile.rejection_reason = None
    profile.is_available = False
    profile.reviewed_by = None
    profile.reviewed_at = None
    _notify_agency(db, "Worker resubmitted verification", f"{worker.name} resubmitted documents for approval.", "worker_verification")
    db.commit()
    return _user_data(worker, db)


@router.get(f"{settings.api_prefix}/workers/{{worker_id}}/avatar")
def get_worker_avatar(worker_id: str, db: Session = Depends(get_db)):
    profile = db.get(WorkerProfile, worker_id)
    if not profile or not profile.profile_photo_path:
        raise HTTPException(status_code=404, detail="Profile photo not found")
    path = Path(settings.upload_dir).resolve() / Path(profile.profile_photo_path).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Profile photo unavailable")
    media_type = ALLOWED_PHOTO_TYPES.get(path.suffix.lower(), ("image/jpeg", b""))[0]
    return StreamingResponse(
        path.open("rb"),
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=300"},
    )


@router.get(f"{settings.api_prefix}/workers/{{worker_id}}/profile")
def get_public_worker_profile(worker_id: str, db: Session = Depends(get_db)):
    worker = db.get(User, worker_id)
    if not worker or worker.role != "worker" or not worker.is_active:
        raise HTTPException(status_code=404, detail="Professional profile not found")
    profile = db.get(WorkerProfile, worker.id)
    if not profile:
        raise HTTPException(status_code=404, detail="Professional profile not found")

    is_verified = bool(profile.verification_status == "Approved" and worker.is_verified)

    extra_categories = db.scalars(
        select(WorkerServiceCategory.category).where(WorkerServiceCategory.worker_id == worker.id)
    ).all()
    categories: list[str] = []
    for cat in [profile.category, *extra_categories]:
        clean = (cat or "").strip()
        if clean and clean.lower() not in {c.lower() for c in categories}:
            categories.append(clean)

    lower_cats = {c.lower() for c in categories}
    offered_services = [
        {
            "id": svc.id,
            "name": svc.name,
            "category": svc.category,
            "subcategory": svc.subcategory,
            "base_price": float(svc.base_price),
        }
        for svc in db.scalars(select(Service).where(Service.active.is_(True)).order_by(Service.id)).all()
        if svc.worker_category.lower() in lower_cats
    ]

    completed_jobs_count = int(
        db.scalar(
            select(func.count(Booking.id)).where(
                Booking.worker_id == worker.id,
                Booking.status.in_(["completed", "closed"]),
            )
        )
        or 0
    )

    review_rows = db.execute(
        select(Review, User.name)
        .join(User, User.id == Review.customer_id)
        .where(Review.worker_id == worker.id)
        .order_by(Review.created_at.desc())
    ).all()
    review_count = len(review_rows)
    average_rating = (
        round(sum(float(review.rating) for review, _ in review_rows) / review_count, 1)
        if review_count > 0
        else None
    )

    def _public_reviewer_name(full_name: str) -> str:
        parts = [p for p in (full_name or "").strip().split() if p]
        if not parts:
            return "Verified Customer"
        if len(parts) == 1:
            return parts[0]
        return f"{parts[0]} {parts[-1][0]}."

    reviews = [
        {
            "id": review.id,
            "rating": int(review.rating),
            "comment": review.comment,
            "reviewer_name": _public_reviewer_name(customer_name),
            "created_at": _aware(review.created_at),
        }
        for review, customer_name in review_rows
    ]

    return {
        "id": worker.id,
        "name": worker.name,
        "category": profile.category,
        "categories": categories,
        "skills": profile.skills,
        "bio": profile.bio,
        "experience_years": int(profile.experience_years) if profile.experience_years is not None else 0,
        "location": profile.location,
        "working_hours": profile.working_hours,
        "availability": profile.availability,
        "avatar_url": f"{settings.api_prefix}/workers/{worker.id}/avatar" if profile.profile_photo_path else None,
        "verified": is_verified,
        "verification_status": profile.verification_status,
        "background_verified": is_verified,
        "id_verified": is_verified,
        "admin_approved": is_verified,
        "rating": average_rating,
        "review_count": review_count,
        "completed_jobs_count": completed_jobs_count,
        "services": offered_services,
        "reviews": reviews,
    }


@router.delete(f"{settings.api_prefix}/worker/documents/{{document_id}}", status_code=204)
def delete_worker_document(document_id: str, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    document = db.get(WorkerDocument, document_id)
    if not document or document.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(settings.upload_dir).resolve() / Path(document.storage_path).name
    if path.exists():
        path.unlink()
    db.delete(document)
    db.commit()


@router.get(f"{settings.api_prefix}/worker/leaves")
def list_worker_leaves(db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    rows = db.scalars(select(WorkerLeave).where(WorkerLeave.worker_id == worker.id).order_by(WorkerLeave.start_date.desc())).all()
    return [{"id": r.id, "start_date": r.start_date, "end_date": r.end_date, "reason": r.reason, "status": r.status, "created_at": r.created_at} for r in rows]


@router.post(f"{settings.api_prefix}/worker/leaves", status_code=201)
def create_worker_leave(payload: WorkerLeaveCreate, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    start = _aware(payload.start_date)
    end = _aware(payload.end_date)
    if end < start:
        raise HTTPException(status_code=422, detail="End date must be after start date")
    row = WorkerLeave(worker_id=worker.id, start_date=start, end_date=end, reason=payload.reason.strip(), status="approved")
    db.add(row)
    db.commit()
    return {"id": row.id, "start_date": row.start_date, "end_date": row.end_date, "reason": row.reason, "status": row.status, "created_at": row.created_at}


@router.delete(f"{settings.api_prefix}/worker/leaves/{{leave_id}}", status_code=204)
def delete_worker_leave(leave_id: str, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    row = db.get(WorkerLeave, leave_id)
    if not row or row.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Leave entry not found")
    db.delete(row)
    db.commit()


@router.get(f"{settings.api_prefix}/worker/portfolio")
def list_worker_portfolio(db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    rows = db.scalars(select(WorkerPortfolioItem).where(WorkerPortfolioItem.worker_id == worker.id).order_by(WorkerPortfolioItem.created_at.desc())).all()
    return [{"id": r.id, "title": r.title, "description": r.description, "category": r.category, "url": f"{settings.api_prefix}/portfolio-photos/{r.id}", "created_at": r.created_at} for r in rows]


@router.post(f"{settings.api_prefix}/worker/portfolio", status_code=201)
async def add_portfolio_item(
    title: str = Form(...),
    description: str = Form(default=""),
    category: str = Form(default="General"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles("worker")),
):
    suffix = Path(file.filename or "").suffix.lower()
    expected = ALLOWED_PHOTO_TYPES.get(suffix)
    if not expected or file.content_type != expected[0]:
        raise HTTPException(status_code=415, detail="Upload a JPG, PNG, or WebP portfolio photo")
    content = await file.read(settings.max_upload_bytes + 1)
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Photos must be 5 MB or smaller")
    if not content.startswith(expected[1]):
        raise HTTPException(status_code=415, detail="Uploaded photo content does not match its file type")
    filename = f"portfolio-{worker.id}-{token_hex(8)}{suffix}"
    path = Path(settings.upload_dir).resolve() / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    row = WorkerPortfolioItem(worker_id=worker.id, title=title.strip()[:160], description=description.strip()[:1000], category=category.strip()[:100], storage_path=filename, content_type=expected[0])
    db.add(row)
    db.commit()
    return {"id": row.id, "title": row.title, "description": row.description, "category": row.category, "url": f"{settings.api_prefix}/portfolio-photos/{row.id}", "created_at": row.created_at}


@router.delete(f"{settings.api_prefix}/worker/portfolio/{{item_id}}", status_code=204)
def delete_portfolio_item(item_id: str, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    row = db.get(WorkerPortfolioItem, item_id)
    if not row or row.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Portfolio item not found")
    path = Path(settings.upload_dir).resolve() / Path(row.storage_path).name
    if path.exists():
        path.unlink()
    db.delete(row)
    db.commit()


@router.get(f"{settings.api_prefix}/portfolio-photos/{{item_id}}")
def get_portfolio_photo(item_id: str, db: Session = Depends(get_db)):
    row = db.get(WorkerPortfolioItem, item_id)
    if not row:
        raise HTTPException(status_code=404, detail="Portfolio photo not found")
    path = Path(settings.upload_dir).resolve() / Path(row.storage_path).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Photo file unavailable")
    return StreamingResponse(path.open("rb"), media_type=row.content_type, headers={"X-Content-Type-Options": "nosniff"})


@router.get(f"{settings.api_prefix}/worker/bank-accounts")
def list_bank_accounts(db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    rows = db.scalars(select(WorkerBankAccount).where(WorkerBankAccount.worker_id == worker.id).order_by(WorkerBankAccount.created_at.desc())).all()
    return [{"id": r.id, "account_holder": r.account_holder, "bank_name": r.bank_name, "account_last4": r.account_last4, "ifsc_code": r.ifsc_code, "upi_id": r.upi_id, "is_primary": r.is_primary} for r in rows]


@router.post(f"{settings.api_prefix}/worker/bank-accounts", status_code=201)
def create_bank_account(payload: WorkerBankAccountCreate, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    digits = "".join(ch for ch in payload.account_number if ch.isdigit())
    if len(digits) < 4:
        raise HTTPException(status_code=422, detail="Enter a valid bank account number")
    existing = db.scalars(select(WorkerBankAccount).where(WorkerBankAccount.worker_id == worker.id)).all()
    for acc in existing:
        acc.is_primary = False
    row = WorkerBankAccount(
        worker_id=worker.id,
        account_holder=payload.account_holder.strip(),
        bank_name=payload.bank_name.strip(),
        account_last4=digits[-4:],
        ifsc_code=payload.ifsc_code.strip().upper(),
        upi_id=payload.upi_id.strip(),
        is_primary=True,
    )
    db.add(row)
    db.commit()
    return {"id": row.id, "account_holder": row.account_holder, "bank_name": row.bank_name, "account_last4": row.account_last4, "ifsc_code": row.ifsc_code, "upi_id": row.upi_id, "is_primary": row.is_primary}


@router.delete(f"{settings.api_prefix}/worker/bank-accounts/{{account_id}}", status_code=204)
def delete_bank_account(account_id: str, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    row = db.get(WorkerBankAccount, account_id)
    if not row or row.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Bank account not found")
    db.delete(row)
    db.commit()


@router.get(f"{settings.api_prefix}/worker/payouts")
def list_worker_payouts(
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles("worker")),
    period: Literal["today", "week", "month"] = "today",
):
    summary = _worker_earnings_summary(db, worker.id, period=period)
    payouts = db.scalars(select(WorkerPayout).where(WorkerPayout.worker_id == worker.id).order_by(WorkerPayout.created_at.desc())).all()
    return {
        "summary": summary,
        "payouts": [
            {
                "id": p.id, "gross_amount": float(p.gross_amount), "commission_rate": float(p.commission_rate),
                "commission_amount": float(p.commission_amount), "net_amount": float(p.net_amount),
                "period_label": p.period_label, "status": p.status, "reference_note": p.reference_note,
                "bank_account_id": p.bank_account_id, "created_at": p.created_at, "processed_at": p.processed_at,
            }
            for p in payouts
        ],
    }


@router.post(f"{settings.api_prefix}/worker/payouts", status_code=201)
def request_worker_payout(payload: WorkerPayoutCreate, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    # Serialize concurrent payout claims per worker to prevent double-withdrawal.
    db.scalar(select(User).where(User.id == worker.id).with_for_update())
    summary = _worker_earnings_summary(db, worker.id, period="month")
    eligible = summary["all_time_eligible_for_payout"]
    if eligible <= 0:
        raise HTTPException(status_code=409, detail="No paid booking earnings are eligible for bank payout yet")
    net_amount = round(payload.amount if payload.amount is not None else eligible, 2)
    if net_amount > eligible + 0.01:
        raise HTTPException(status_code=409, detail="Requested payout exceeds verified net earnings")
    bank_id = payload.bank_account_id
    if bank_id:
        bank = db.get(WorkerBankAccount, bank_id)
        if not bank or bank.worker_id != worker.id:
            raise HTTPException(status_code=404, detail="Bank account not found")
    else:
        primary = db.scalar(select(WorkerBankAccount).where(WorkerBankAccount.worker_id == worker.id, WorkerBankAccount.is_primary.is_(True)))
        if not primary:
            raise HTTPException(status_code=409, detail="Add a bank account before requesting a direct bank payout")
        bank_id = primary.id

    rate = summary["commission_rate"]
    factor = max(0.01, 1.0 - (rate / 100.0))
    gross = round(net_amount / factor, 2)
    commission = round(gross - net_amount, 2)
    payout = WorkerPayout(
        worker_id=worker.id,
        bank_account_id=bank_id,
        gross_amount=gross,
        commission_rate=rate,
        commission_amount=commission,
        net_amount=net_amount,
        period_label=payload.period_label.strip(),
        status="requested",
    )
    db.add(payout)
    _notify_agency(db, "New worker payout request", f"{worker.name} requested a direct bank payout of ₹{net_amount:,.2f}.", "payout")
    db.commit()
    return {
        "id": payout.id, "gross_amount": float(payout.gross_amount), "commission_rate": float(payout.commission_rate),
        "commission_amount": float(payout.commission_amount), "net_amount": float(payout.net_amount),
        "period_label": payout.period_label, "status": payout.status, "created_at": payout.created_at,
    }
