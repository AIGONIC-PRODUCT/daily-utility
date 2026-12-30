import re
from datetime import timedelta
from fastapi import APIRouter, Query
from sqlalchemy import case
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _get_setting_float, _notify, _service_data, _services_data, _users_data
from app.services.reports import (
    build_pdf_report,
    build_xlsx_report,
    customer_report_table,
    get_user_report_records,
    get_worker_report_records,
    worker_report_table,
)
from app.schemas import (
    BranchCreate, CampaignCreate, CategoryCreate, ComplaintUpdate,
    PayoutStatusUpdate, PlatformSettingsUpdate, ServiceCreate, ServiceUpdate,
    SubcategoryCreate,
)
from app.services.redis_cache import invalidate_catalog_cache

router = APIRouter()


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "category"


@router.get(f"{settings.api_prefix}/agency/services")
def agency_services(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    services = db.scalars(select(Service).order_by(Service.name)).all()
    return [{**item, "active": service.active} for service, item in zip(services, _services_data(services, db))]


@router.post(f"{settings.api_prefix}/agency/services", status_code=201)
def create_service(payload: ServiceCreate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    values = payload.model_dump()
    if values["is_free"]:
        values["base_price"] = 0
    service = Service(**values, active=True)
    db.add(service)
    db.commit()
    db.refresh(service)
    invalidate_catalog_cache()
    return {**_service_data(service, db), "active": service.active}


@router.patch(f"{settings.api_prefix}/agency/services/{{service_id}}")
def update_service(service_id: int, payload: ServiceUpdate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    service = db.get(Service, service_id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    values = payload.model_dump(exclude_unset=True)
    if values.get("is_free") is True:
        values["base_price"] = 0
    elif values.get("is_free") is False and "base_price" not in values:
        values["base_price"] = 0
    for key, value in values.items():
        setattr(service, key, value)
    db.commit()
    db.refresh(service)
    invalidate_catalog_cache()
    return {**_service_data(service, db), "active": service.active}


@router.delete(f"{settings.api_prefix}/agency/services/{{service_id}}", status_code=204)
def deactivate_service(service_id: int, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    service = db.get(Service, service_id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    service.active = False
    db.commit()
    invalidate_catalog_cache()


@router.post(f"{settings.api_prefix}/agency/categories", status_code=201)
def create_category(payload: CategoryCreate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    slug = _slugify(payload.name)
    if db.scalar(select(ServiceCategory).where(or_(ServiceCategory.slug == slug, func.lower(ServiceCategory.name) == payload.name.strip().lower()))):
        raise HTTPException(status_code=409, detail="Category already exists")
    cat = ServiceCategory(name=payload.name.strip(), slug=slug, description=payload.description.strip(), image_key=payload.image_key, sort_order=payload.sort_order, active=True)
    db.add(cat)
    db.commit()
    invalidate_catalog_cache()
    return {"id": cat.id, "name": cat.name, "slug": cat.slug, "description": cat.description, "image_key": cat.image_key, "sort_order": cat.sort_order}


@router.post(f"{settings.api_prefix}/agency/subcategories", status_code=201)
def create_subcategory(payload: SubcategoryCreate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    cat = db.get(ServiceCategory, payload.category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    slug = _slugify(payload.name)
    sub = ServiceSubcategory(category_id=cat.id, name=payload.name.strip(), slug=slug, description=payload.description.strip(), active=True)
    db.add(sub)
    db.commit()
    invalidate_catalog_cache()
    return {"id": sub.id, "category_id": sub.category_id, "name": sub.name, "slug": sub.slug, "description": sub.description}


@router.get(f"{settings.api_prefix}/agency/dashboard")
def agency_dashboard(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    workers_total = db.scalar(select(func.count(WorkerProfile.user_id))) or 0
    pending_workers = db.scalar(select(func.count(WorkerProfile.user_id)).where(WorkerProfile.verification_status == "Pending")) or 0
    bookings_total = db.scalar(select(func.count(Booking.id))) or 0
    pending_bookings = db.scalar(select(func.count(Booking.id)).where(Booking.status == "pending")) or 0
    revenue = db.scalar(select(func.coalesce(func.sum(Invoice.total_amount), 0)).where(Invoice.payment_status == "paid")) or 0
    completed_total = db.scalar(select(func.count(Booking.id)).where(Booking.status.in_(["completed", "closed"]))) or 0
    average_rating = db.scalar(select(func.avg(Review.rating)))
    open_complaints = db.scalar(select(func.count(Complaint.id)).where(Complaint.status.in_(["open", "investigating"]))) or 0
    pending_payouts = db.scalar(select(func.count(WorkerPayout.id)).where(WorkerPayout.status == "requested")) or 0
    return {
        "workers_total": workers_total,
        "workers_pending": pending_workers,
        "bookings_total": bookings_total,
        "bookings_pending": pending_bookings,
        "completed_total": completed_total,
        "average_rating": round(float(average_rating), 2) if average_rating is not None else None,
        "revenue_paid": float(revenue),
        "open_complaints": open_complaints,
        "pending_payouts": pending_payouts,
    }


@router.get(f"{settings.api_prefix}/agency/analytics")
def agency_analytics(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    rows = db.execute(select(Booking.status, func.count(Booking.id)).group_by(Booking.status)).all()
    demand = db.execute(select(Service.name, func.count(Booking.id)).join(Booking, Booking.service_id == Service.id).group_by(Service.id, Service.name).order_by(func.count(Booking.id).desc())).all()
    rating = db.scalar(select(func.avg(Review.rating)))
    now = now_utc()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today_start.replace(day=1)
    year_start = today_start.replace(month=1, day=1)

    paid_invoices = db.scalars(select(Invoice).where(Invoice.payment_status == "paid")).all()
    revenue = sum(float(inv.total_amount) for inv in paid_invoices)
    daily_revenue = sum(float(inv.total_amount) for inv in paid_invoices if _aware(inv.created_at) >= today_start)
    monthly_revenue = sum(float(inv.total_amount) for inv in paid_invoices if _aware(inv.created_at) >= month_start)
    yearly_revenue = sum(float(inv.total_amount) for inv in paid_invoices if _aware(inv.created_at) >= year_start)

    commission_rate = _get_setting_float(db, "commission_percent", 10.0)
    platform_commission = round(revenue * (commission_rate / 100.0), 2)
    refund_total_paise = db.scalar(select(func.coalesce(func.sum(PaymentRefund.amount_paise), 0)).where(PaymentRefund.status == "processed")) or 0
    refund_count = db.scalar(select(func.count(PaymentRefund.id))) or 0

    booking_rows = db.scalars(select(Booking.created_at).where(Booking.created_at >= now - timedelta(days=6))).all()
    daily: dict[str, int] = {}
    for created in booking_rows:
        day = _aware(created).date().isoformat()
        daily[day] = daily.get(day, 0) + 1

    all_bookings = db.scalars(select(Booking)).all()
    location_counts: dict[str, int] = {}
    for b in all_bookings:
        city = b.address.split(",")[-1].strip()[:40] if b.address else "Unknown"
        location_counts[city] = location_counts.get(city, 0) + 1
    location_demand = [{"location": loc, "bookings": cnt} for loc, cnt in sorted(location_counts.items(), key=lambda x: -x[1])[:6]]

    top_workers_raw = db.execute(
        select(User.id, User.name, WorkerProfile.category, func.avg(Review.rating), func.count(Review.id))
        .join(WorkerProfile, WorkerProfile.user_id == User.id)
        .join(Review, Review.worker_id == User.id)
        .group_by(User.id, User.name, WorkerProfile.category)
        .order_by(func.avg(Review.rating).desc(), func.count(Review.id).desc())
        .limit(5)
    ).all()

    customers_total = db.scalar(select(func.count(User.id)).where(User.role == "customer")) or 0
    workers_total = db.scalar(select(func.count(User.id)).where(User.role == "worker")) or 0
    agencies_total = db.scalar(select(func.count(User.id)).where(User.role == "agency")) or 0
    bookings_total = len(all_bookings)
    pending_total = sum(1 for b in all_bookings if b.status == "pending")
    completed_total = sum(1 for b in all_bookings if b.status in {"completed", "closed"})
    cancelled_total = sum(1 for b in all_bookings if b.status == "cancelled")
    active_workers = db.scalar(select(func.count(WorkerProfile.user_id)).where(WorkerProfile.verification_status == "Approved")) or 0

    return {
        "customers_total": customers_total,
        "workers_total": workers_total,
        "agencies_total": agencies_total,
        "bookings_total": bookings_total,
        "pending_total": pending_total,
        "completed_total": completed_total,
        "cancelled_total": cancelled_total,
        "active_workers": active_workers,
        "bookings_by_day": [{"day": day, "bookings": daily.get(day, 0)} for day in sorted(daily)],
        "bookings_by_status": {status_name: total for status_name, total in rows},
        "service_demand": [{"service": name, "bookings": total} for name, total in demand],
        "location_demand": location_demand,
        "top_rated_workers": [{"id": wid, "name": name, "category": cat, "rating": round(float(avg_r), 2), "reviews": cnt} for wid, name, cat, avg_r, cnt in top_workers_raw],
        "average_rating": round(float(rating), 2) if rating is not None else None,
        "paid_revenue": float(revenue),
        "daily_revenue": round(daily_revenue, 2),
        "monthly_revenue": round(monthly_revenue, 2),
        "yearly_revenue": round(yearly_revenue, 2),
        "platform_commission": platform_commission,
        "commission_rate": commission_rate,
        "refunds_total_inr": round(refund_total_paise / 100.0, 2),
        "refunds_count": refund_count,
    }


@router.get(f"{settings.api_prefix}/agency/workers")
def agency_workers(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    users = db.scalars(select(User).join(WorkerProfile, WorkerProfile.user_id == User.id).order_by(WorkerProfile.created_at.desc())).all()
    if not users:
        return []
    user_ids = [user.id for user in users]
    docs_by_worker: dict[str, list[dict]] = {}
    for doc in db.scalars(
        select(WorkerDocument)
        .where(WorkerDocument.worker_id.in_(user_ids))
        .order_by(
            case((WorkerDocument.doc_kind == "identity", 0), else_=1),
            WorkerDocument.created_at.desc(),
            WorkerDocument.id.asc(),
        )
    ).all():
        docs_by_worker.setdefault(doc.worker_id, []).append(
            {
                "id": doc.id,
                "filename": doc.filename,
                "content_type": doc.content_type,
                "doc_kind": doc.doc_kind,
                "document_type": doc.document_type,
                "expiry_date": doc.expiry_date,
                "created_at": doc.created_at,
            }
        )
    return [
        {**user_data, "is_active": user.is_active, "documents": docs_by_worker.get(user.id, [])}
        for user, user_data in zip(users, _users_data(users, db))
    ]


@router.get(f"{settings.api_prefix}/agency/expiring-documents")
def expiring_documents(days: int = 30, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    cutoff = now_utc() + timedelta(days=days)
    docs = db.scalars(select(WorkerDocument).where(WorkerDocument.expiry_date.is_not(None), WorkerDocument.expiry_date <= cutoff).order_by(WorkerDocument.expiry_date)).all()
    worker_ids = {d.worker_id for d in docs}
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_(worker_ids))).all()} if worker_ids else {}
    return [
        {"id": d.id, "worker_id": d.worker_id, "worker_name": names.get(d.worker_id, "Worker"), "filename": d.filename, "expiry_date": d.expiry_date}
        for d in docs
    ]


@router.get(f"{settings.api_prefix}/agency/users")
def agency_users(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    users = db.scalars(select(User).order_by(User.created_at.desc())).all()
    return [{**user_data, "is_active": user.is_active} for user, user_data in zip(users, _users_data(users, db))]


@router.get(f"{settings.api_prefix}/agency/reports/users")
def user_reports(search: str = Query(default=""), db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    records = get_user_report_records(db, search=search)
    return {
        "total": len(records),
        "generated_at": now_utc().isoformat(),
        "records": records,
    }


@router.get(f"{settings.api_prefix}/agency/reports/workers")
def worker_reports(search: str = Query(default=""), db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    records = get_worker_report_records(db, search=search)
    return {
        "total": len(records),
        "generated_at": now_utc().isoformat(),
        "records": records,
    }


def _report_export_response(
    title: str,
    sheet_name: str,
    base_filename: str,
    fmt: str,
    table_tuple: tuple[list[str], list[list[str]], list[float]],
):
    headers, rows, col_widths_mm = table_tuple
    generated_at = now_utc().strftime("%Y-%m-%d %H:%M UTC")
    normalized = fmt.strip().lower()
    if normalized == "xlsx":
        buf = build_xlsx_report(title, sheet_name, headers, rows, generated_at)
        return StreamingResponse(
            buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{base_filename}.xlsx"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    if normalized == "pdf":
        buf = build_pdf_report(title, headers, rows, col_widths_mm, generated_at)
        return StreamingResponse(
            buf,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{base_filename}.pdf"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    raise HTTPException(status_code=422, detail="Unsupported report format. Use xlsx or pdf.")


@router.get(f"{settings.api_prefix}/agency/reports/users/export")
def export_user_report(
    format: str = Query(default="xlsx"),
    search: str = Query(default=""),
    db: Session = Depends(get_db),
    agency: User = Depends(require_roles("agency")),
):
    records = get_user_report_records(db, search=search)
    return _report_export_response("User Reports", "User Reports", "User_Report", format, customer_report_table(records))


@router.get(f"{settings.api_prefix}/agency/reports/workers/export")
def export_worker_report(
    format: str = Query(default="xlsx"),
    search: str = Query(default=""),
    db: Session = Depends(get_db),
    agency: User = Depends(require_roles("agency")),
):
    records = get_worker_report_records(db, search=search)
    return _report_export_response("Worker Reports", "Worker Reports", "Worker_Report", format, worker_report_table(records))


@router.patch(f"{settings.api_prefix}/agency/users/{{user_id}}/status")
def update_user_status(user_id: str, payload: UserStatusUpdate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    target = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if not target:
        raise HTTPException(status_code=404, detail="Account not found")
    if target.id == agency.id and not payload.is_active:
        raise HTTPException(status_code=409, detail="You cannot deactivate your own agency account")
    if target.role == "agency" and not payload.is_active:
        active_agencies = db.scalar(select(func.count(User.id)).where(User.role == "agency", User.is_active.is_(True))) or 0
        if active_agencies <= 1:
            raise HTTPException(status_code=409, detail="At least one active agency account must remain")
    if not payload.is_active and target.is_active:
        active_booking = db.scalar(
            select(Booking.id).where(
                Booking.status.in_(["pending", "assigned", "accepted", "on_the_way", "arrived", "in_progress"]),
                or_(Booking.customer_id == target.id, Booking.worker_id == target.id),
            ).limit(1)
        )
        if active_booking:
            raise HTTPException(status_code=409, detail="Resolve or reassign this account's active bookings before deactivation")
    action = "account_activated" if payload.is_active else "account_deactivated"
    target.is_active = payload.is_active
    db.add(AdminAuditLog(admin_id=agency.id, target_user_id=target.id, action=action, reason=payload.reason.strip()))
    db.commit()
    return {"id": target.id, "is_active": target.is_active, "action": action}


@router.get(f"{settings.api_prefix}/agency/audit-logs")
def agency_audit_logs(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    rows = db.scalars(select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).limit(100)).all()
    if not rows:
        return []
    user_ids = {row.admin_id for row in rows} | {row.target_user_id for row in rows}
    names = {user.id: user.name for user in db.scalars(select(User).where(User.id.in_(user_ids))).all()}
    return [{
        "id": row.id,
        "action": row.action,
        "reason": row.reason,
        "created_at": row.created_at,
        "admin": names.get(row.admin_id, "Unknown"),
        "target": names.get(row.target_user_id, "Unknown"),
    } for row in rows]


@router.patch(f"{settings.api_prefix}/agency/workers/{{worker_id}}/verification")
def verify_worker(worker_id: str, payload: WorkerVerification, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    profile = db.get(WorkerProfile, worker_id)
    worker = db.get(User, worker_id)
    if not profile or not worker:
        raise HTTPException(status_code=404, detail="Worker not found")
    if payload.decision == "rejected" and not payload.reason.strip():
        raise HTTPException(status_code=422, detail="A rejection reason is required")
    if payload.decision == "approved" and not db.scalar(select(WorkerDocument.id).where(WorkerDocument.worker_id == worker_id).limit(1)):
        raise HTTPException(status_code=409, detail="Review at least one uploaded identity document before approval")
    profile.verification_status = "Approved" if payload.decision == "approved" else "Rejected"
    profile.rejection_reason = None if payload.decision == "approved" else payload.reason.strip()
    profile.reviewed_by = agency.id
    profile.reviewed_at = now_utc()
    if payload.decision == "rejected":
        profile.is_available = False
        pending_offers = db.scalars(
            select(BookingOffer).where(BookingOffer.worker_id == worker.id, BookingOffer.status == "pending")
        ).all()
        offered_booking_ids = [offer.booking_id for offer in pending_offers]
        for offer in pending_offers:
            offer.status = "withdrawn"
        if offered_booking_ids:
            stale_notifications = db.scalars(
                select(Notification).where(
                    Notification.user_id == worker.id,
                    Notification.kind == "job_request",
                    Notification.booking_id.in_(offered_booking_ids),
                )
            ).all()
            for notif in stale_notifications:
                db.delete(notif)
    _notify(db, worker.id, f"Worker application {payload.decision}", "Your profile is approved. You can now turn availability ON." if payload.decision == "approved" else f"Your application was rejected: {payload.reason.strip()}", "worker_verification")
    db.commit()
    return {
        "worker_id": worker.id,
        "verification_status": profile.verification_status,
        "rejection_reason": profile.rejection_reason,
        "is_available": profile.is_available,
        "reviewed_by": profile.reviewed_by,
        "reviewed_at": profile.reviewed_at,
    }


@router.get(f"{settings.api_prefix}/agency/workers/{{worker_id}}/documents/{{document_id}}")
def worker_document(worker_id: str, document_id: str, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    document = db.get(WorkerDocument, document_id)
    if not document or document.worker_id != worker_id:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(settings.upload_dir).resolve() / Path(document.storage_path).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Document file is unavailable")
    return StreamingResponse(path.open("rb"), media_type=document.content_type, headers={
        "Content-Disposition": f"attachment; filename=\"{document.filename}\"",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    })


@router.delete(f"{settings.api_prefix}/agency/workers/{{worker_id}}/documents/{{document_id}}", status_code=204)
def delete_worker_document(worker_id: str, document_id: str, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    document = db.get(WorkerDocument, document_id)
    if not document or document.worker_id != worker_id:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(settings.upload_dir).resolve() / Path(document.storage_path).name
    if path.exists():
        path.unlink()
    db.delete(document)
    db.commit()


@router.get(f"{settings.api_prefix}/agency/branches")
def list_branches(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    rows = db.scalars(select(AgencyBranch).order_by(AgencyBranch.created_at.desc())).all()
    return [{"id": r.id, "name": r.name, "city": r.city, "address": r.address, "phone": r.phone, "manager_name": r.manager_name, "active": r.active} for r in rows]


@router.post(f"{settings.api_prefix}/agency/branches", status_code=201)
def create_branch(payload: BranchCreate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    row = AgencyBranch(**payload.model_dump(), active=True)
    db.add(row)
    db.commit()
    return {"id": row.id, "name": row.name, "city": row.city, "address": row.address, "phone": row.phone, "manager_name": row.manager_name, "active": row.active}


@router.delete(f"{settings.api_prefix}/agency/branches/{{branch_id}}", status_code=204)
def delete_branch(branch_id: str, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    row = db.get(AgencyBranch, branch_id)
    if not row:
        raise HTTPException(status_code=404, detail="Branch not found")
    db.delete(row)
    db.commit()
    invalidate_catalog_cache()


@router.get(f"{settings.api_prefix}/agency/campaigns")
def list_agency_campaigns(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    rows = db.scalars(select(PromotionalCampaign).order_by(PromotionalCampaign.created_at.desc())).all()
    return [{"id": r.id, "title": r.title, "subtitle": r.subtitle, "badge": r.badge, "discount_text": r.discount_text, "target_category": r.target_category, "active": r.active} for r in rows]


@router.post(f"{settings.api_prefix}/agency/campaigns", status_code=201)
def create_campaign(payload: CampaignCreate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    row = PromotionalCampaign(**payload.model_dump(), active=True)
    db.add(row)
    db.commit()
    invalidate_catalog_cache()
    return {"id": row.id, "title": row.title, "subtitle": row.subtitle, "badge": row.badge, "discount_text": row.discount_text, "target_category": row.target_category, "active": row.active}


@router.delete(f"{settings.api_prefix}/agency/campaigns/{{campaign_id}}", status_code=204)
def delete_campaign(campaign_id: str, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    row = db.get(PromotionalCampaign, campaign_id)
    if not row:
        raise HTTPException(status_code=404, detail="Campaign not found")
    db.delete(row)
    db.commit()
    invalidate_catalog_cache()


@router.get(f"{settings.api_prefix}/agency/settings")
def get_platform_settings(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    return {
        "commission_percent": _get_setting_float(db, "commission_percent", 10.0),
        "gst_percent": _get_setting_float(db, "gst_percent", 0.0),
    }


@router.patch(f"{settings.api_prefix}/agency/settings")
def update_platform_settings(payload: PlatformSettingsUpdate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    for key, val in (("commission_percent", str(payload.commission_percent)), ("gst_percent", str(payload.gst_percent))):
        row = db.get(PlatformSetting, key)
        if row:
            row.value = val
        else:
            db.add(PlatformSetting(key=key, value=val))
    db.commit()
    return {"commission_percent": payload.commission_percent, "gst_percent": payload.gst_percent}


@router.get(f"{settings.api_prefix}/agency/complaints")
def list_all_complaints(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    rows = db.scalars(select(Complaint).order_by(Complaint.created_at.desc())).all()
    user_ids = {r.reporter_id for r in rows} | {r.against_user_id for r in rows if r.against_user_id}
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()} if user_ids else {}
    return [
        {
            "id": r.id, "booking_id": r.booking_id, "reporter": names.get(r.reporter_id, "User"),
            "against": names.get(r.against_user_id, None) if r.against_user_id else None,
            "kind": r.kind, "category": r.category, "severity": r.severity,
            "description": r.description, "ai_classification": r.ai_classification,
            "status": r.status, "resolution_note": r.resolution_note,
            "created_at": r.created_at, "resolved_at": r.resolved_at,
        }
        for r in rows
    ]


@router.patch(f"{settings.api_prefix}/agency/complaints/{{complaint_id}}")
def update_complaint(complaint_id: str, payload: ComplaintUpdate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    row = db.get(Complaint, complaint_id)
    if not row:
        raise HTTPException(status_code=404, detail="Complaint not found")
    row.status = payload.status
    row.resolution_note = payload.resolution_note.strip()
    if payload.status in {"resolved", "dismissed"}:
        row.resolved_at = now_utc()
    _notify(db, row.reporter_id, f"{row.kind.title()} {payload.status}", f"Your {row.kind} status was updated to {payload.status}.", "complaint", row.booking_id)
    db.commit()
    return {"id": row.id, "status": row.status, "resolution_note": row.resolution_note, "resolved_at": row.resolved_at}


@router.get(f"{settings.api_prefix}/agency/payouts")
def list_all_payouts(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    rows = db.scalars(select(WorkerPayout).order_by(WorkerPayout.created_at.desc())).all()
    wids = {r.worker_id for r in rows}
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_(wids))).all()} if wids else {}
    return [
        {
            "id": r.id, "worker_id": r.worker_id, "worker_name": names.get(r.worker_id, "Worker"),
            "gross_amount": float(r.gross_amount), "commission_rate": float(r.commission_rate),
            "commission_amount": float(r.commission_amount), "net_amount": float(r.net_amount),
            "period_label": r.period_label, "status": r.status, "reference_note": r.reference_note,
            "created_at": r.created_at, "processed_at": r.processed_at,
        }
        for r in rows
    ]


@router.patch(f"{settings.api_prefix}/agency/payouts/{{payout_id}}")
def update_payout_status(payout_id: str, payload: PayoutStatusUpdate, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    row = db.scalar(select(WorkerPayout).where(WorkerPayout.id == payout_id).with_for_update())
    if not row:
        raise HTTPException(status_code=404, detail="Payout request not found")
    if row.status in {"paid", "rejected"} and payload.status != row.status:
        raise HTTPException(status_code=409, detail=f"Payout is already {row.status} and cannot move to {payload.status}")
    row.status = payload.status
    row.reference_note = payload.reference_note.strip()
    if payload.status in {"paid", "rejected"}:
        row.processed_at = now_utc()
    _notify(db, row.worker_id, f"Bank payout {payload.status}", f"Your payout of ₹{float(row.net_amount):,.2f} is now {payload.status}.", "payout")
    db.commit()
    return {"id": row.id, "status": row.status, "reference_note": row.reference_note, "processed_at": row.processed_at}
