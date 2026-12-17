from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _notify, _service_data, _services_data, _users_data
from app.schemas import ServiceCreate, ServiceUpdate

router = APIRouter()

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
    return {**_service_data(service, db), "active": service.active}


@router.delete(f"{settings.api_prefix}/agency/services/{{service_id}}", status_code=204)
def deactivate_service(service_id: int, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    service = db.get(Service, service_id)
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    service.active = False
    db.commit()


@router.get(f"{settings.api_prefix}/agency/dashboard")
def agency_dashboard(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    workers_total = db.scalar(select(func.count(WorkerProfile.user_id))) or 0
    pending_workers = db.scalar(select(func.count(WorkerProfile.user_id)).where(WorkerProfile.verification_status == "Pending")) or 0
    bookings_total = db.scalar(select(func.count(Booking.id))) or 0
    pending_bookings = db.scalar(select(func.count(Booking.id)).where(Booking.status == "pending")) or 0
    revenue = db.scalar(select(func.coalesce(func.sum(Invoice.total_amount), 0)).where(Invoice.payment_status == "paid")) or 0
    completed_total = db.scalar(select(func.count(Booking.id)).where(Booking.status.in_(["completed", "closed"]))) or 0
    average_rating = db.scalar(select(func.avg(Review.rating)))
    return {"workers_total": workers_total, "workers_pending": pending_workers, "bookings_total": bookings_total, "bookings_pending": pending_bookings, "completed_total": completed_total, "average_rating": round(float(average_rating), 2) if average_rating is not None else None, "revenue_paid": float(revenue)}


@router.get(f"{settings.api_prefix}/agency/analytics")
def agency_analytics(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    rows = db.execute(select(Booking.status, func.count(Booking.id)).group_by(Booking.status)).all()
    demand = db.execute(select(Service.name, func.count(Booking.id)).join(Booking, Booking.service_id == Service.id).group_by(Service.id, Service.name).order_by(func.count(Booking.id).desc())).all()
    rating = db.scalar(select(func.avg(Review.rating)))
    revenue = db.scalar(select(func.coalesce(func.sum(Invoice.total_amount), 0)).where(Invoice.payment_status == "paid")) or 0
    booking_rows = db.scalars(select(Booking.created_at).where(Booking.created_at >= now_utc() - timedelta(days=6))).all()
    daily: dict[str, int] = {}
    for created in booking_rows:
        day = _aware(created).date().isoformat()
        daily[day] = daily.get(day, 0) + 1
    bookings_total = db.scalar(select(func.count(Booking.id))) or 0
    completed_total = db.scalar(select(func.count(Booking.id)).where(Booking.status.in_(["completed", "closed"]))) or 0
    active_workers = db.scalar(select(func.count(WorkerProfile.user_id)).where(WorkerProfile.verification_status == "Approved")) or 0
    return {"bookings_total": bookings_total, "completed_total": completed_total, "active_workers": active_workers, "bookings_by_day": [{"day": day, "bookings": daily.get(day, 0)} for day in sorted(daily)], "bookings_by_status": {status_name: total for status_name, total in rows}, "service_demand": [{"service": name, "bookings": total} for name, total in demand], "average_rating": round(float(rating), 2) if rating is not None else None, "paid_revenue": float(revenue)}


@router.get(f"{settings.api_prefix}/agency/workers")
def agency_workers(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    users = db.scalars(select(User).join(WorkerProfile, WorkerProfile.user_id == User.id).order_by(WorkerProfile.created_at.desc())).all()
    if not users:
        return []
    user_ids = [user.id for user in users]
    docs_by_worker: dict[str, list[dict]] = {}
    for doc in db.scalars(select(WorkerDocument).where(WorkerDocument.worker_id.in_(user_ids)).order_by(WorkerDocument.created_at.desc())).all():
        docs_by_worker.setdefault(doc.worker_id, []).append(
            {"id": doc.id, "filename": doc.filename, "content_type": doc.content_type, "created_at": doc.created_at}
        )
    return [
        {**user_data, "is_active": user.is_active, "documents": docs_by_worker.get(user.id, [])}
        for user, user_data in zip(users, _users_data(users, db))
    ]


@router.get(f"{settings.api_prefix}/agency/users")
def agency_users(db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    users = db.scalars(select(User).order_by(User.created_at.desc())).all()
    return [{**user_data, "is_active": user.is_active} for user, user_data in zip(users, _users_data(users, db))]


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
    _notify(db, worker.id, f"Worker application {payload.decision}", "Your profile is approved and eligible for matching assignments." if payload.decision == "approved" else f"Your application was rejected: {payload.reason.strip()}", "worker_verification")
    db.commit()
    return {"worker_id": worker.id, "verification_status": profile.verification_status, "rejection_reason": profile.rejection_reason}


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
