import hashlib
import json
from fastapi import APIRouter, BackgroundTasks, Body, File, Form, Header, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
import hmac
import re
from secrets import token_urlsafe
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from app.core.dependencies import AUTH_COOKIE_NAME
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import (
    _aware, _booking_billing_totals, _booking_data, _bookings_data, _duration_minutes,
    _ensure_no_pending_charges, _event, _get_booking, _haversine_km, _new_pin, _notify,
    _notify_agency, _offer_booking_to_workers,
)
from app.schemas import (
    BatchBookingCreate, BookingCancelOptionalRequest, BookingMessageCreate,
    BookingShareRequest, BookingUpdate, ComplaintCreate,
    NoShowReportRequest, OtpVerificationPayload,
)

router = APIRouter()


def _generate_unique_booking_otp(db: Session, exclude: set[str] | None = None) -> str:
    """Generate a cryptographically random 4-digit OTP (leading zeros preserved) distinct from active bookings."""
    active_otps = set(
        db.scalars(
            select(Booking.booking_otp).where(
                Booking.booking_otp.is_not(None),
                Booking.status.notin_(["completed", "closed", "cancelled"]),
            )
        ).all()
    )
    active_completion_otps = set(
        db.scalars(
            select(Booking.completion_otp).where(
                Booking.completion_otp.is_not(None),
                Booking.status.notin_(["completed", "closed", "cancelled"]),
            )
        ).all()
    )
    disallowed = active_otps | active_completion_otps | (exclude or set())
    for _ in range(100):
        candidate = f"{randbelow(10000):04d}"
        if candidate not in disallowed:
            return candidate
    # Fallback still uses CSPRNG if active pool is unusually dense
    return f"{randbelow(10000):04d}"


def _create_single_booking(
    db: Session,
    user: User,
    *,
    service: Service,
    booking_type: str,
    priority: str,
    scheduled_at: datetime,
    address: str,
    latitude: float | None,
    longitude: float | None,
    instructions: str,
    preferred_worker_id: str | None = None,
    parent_booking_id: str | None = None,
    items: list[tuple[Service, int]] | None = None,
    exclude_otps: set[str] | None = None,
) -> Booking:
    code = f"WC-{datetime.now(timezone.utc):%y%m%d}-{token_hex(3).upper()}"
    line_items = items or [(service, 1)]
    base_amount = sum(0.0 if svc.is_free else float(svc.base_price) * qty for svc, qty in line_items)
    total_minutes = sum(_duration_minutes(svc.duration) * qty for svc, qty in line_items)
    taken = set(exclude_otps or set())
    arrival_otp = _generate_unique_booking_otp(db, taken)
    taken.add(arrival_otp)
    completion_otp = _generate_unique_booking_otp(db, taken)
    if exclude_otps is not None:
        exclude_otps.add(arrival_otp)
        exclude_otps.add(completion_otp)
    booking = Booking(
        code=code,
        customer_id=user.id,
        organization_id=user.organization_id,
        service_id=service.id,
        scheduled_at=scheduled_at,
        booking_type=booking_type,
        priority=priority,
        address=address.strip(),
        service_latitude=latitude,
        service_longitude=longitude,
        instructions=instructions,
        base_amount=base_amount,
        estimated_duration_minutes=total_minutes,
        booking_otp=arrival_otp,
        completion_otp=completion_otp,
        parent_booking_id=parent_booking_id,
        status="pending",
    )
    db.add(booking)
    db.flush()
    for svc, qty in line_items:
        db.add(BookingItem(
            booking_id=booking.id,
            service_id=svc.id,
            service_name=svc.name,
            quantity=qty,
            unit_price=0.0 if svc.is_free else float(svc.base_price),
            duration=svc.duration,
        ))
    _event(db, booking, user, "created", None, "pending", "Customer created the booking")
    title = "Instant service request" if booking_type == "instant" else "New service request"
    offered_count = _offer_booking_to_workers(
        db,
        booking,
        service,
        title=title,
        preferred_worker_id=preferred_worker_id,
    )
    if not offered_count:
        _notify_agency(db, "New booking needs assignment", f"{code} · {service.name} in {booking.address}", "booking", booking.id)
    else:
        _notify_agency(db, "Service request sent to professionals", f"{code} · {service.name} in {booking.address}", "booking", booking.id)
    _notify(
        db,
        user.id,
        "Booking Request Received",
        f"We received your service request {code} and are finding an available professional.",
        "booking",
        booking.id,
    )
    return booking


@router.post(f"{settings.api_prefix}/bookings", status_code=201)
def create_booking(
    payload: BookingCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    raw_idem = idempotency_key.strip()[:128] if isinstance(idempotency_key, str) and idempotency_key.strip() else None
    request_hash = ""
    if raw_idem:
        canonical = json.dumps(
            {
                "service_id": payload.service_id,
                "booking_type": payload.booking_type,
                "scheduled_at": payload.scheduled_at.isoformat() if payload.scheduled_at else None,
                "address": payload.address.strip(),
                "latitude": payload.latitude,
                "longitude": payload.longitude,
                "instructions": payload.instructions,
                "preferred_worker_id": payload.preferred_worker_id,
                "items": [{"service_id": i.service_id, "quantity": i.quantity} for i in payload.items],
            },
            sort_keys=True,
        )
        request_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        existing_idem = db.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.user_id == user.id,
                IdempotencyRecord.endpoint == "POST:/api/bookings",
                IdempotencyRecord.idempotency_key == raw_idem,
            )
        )
        if existing_idem:
            if existing_idem.request_hash != request_hash:
                raise HTTPException(status_code=409, detail="Idempotency-Key was reused with different booking details")
            return JSONResponse(status_code=existing_idem.status_code, content=existing_idem.response_payload)

    service = db.get(Service, payload.service_id)
    if not service or not service.active:
        raise HTTPException(status_code=404, detail="Service not found")
    if payload.booking_type == "instant":
        scheduled_at = now_utc()
    else:
        scheduled_at = payload.scheduled_at
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        if scheduled_at <= now_utc():
            raise HTTPException(status_code=422, detail="Choose a future date and time")

    line_items: list[tuple[Service, int]] = []
    if payload.items:
        for item in payload.items:
            svc = db.get(Service, item.service_id)
            if not svc or not svc.active:
                raise HTTPException(status_code=404, detail=f"Service {item.service_id} not found")
            line_items.append((svc, item.quantity))
    else:
        line_items = [(service, 1)]

    booking = _create_single_booking(
        db,
        user,
        service=service,
        booking_type=payload.booking_type,
        priority="normal",
        scheduled_at=scheduled_at,
        address=payload.address,
        latitude=payload.latitude,
        longitude=payload.longitude,
        instructions=payload.instructions,
        preferred_worker_id=payload.preferred_worker_id,
        items=line_items,
    )
    response_data = _booking_data(db, booking, viewer=user)
    if raw_idem:
        db.add(
            IdempotencyRecord(
                user_id=user.id,
                endpoint="POST:/api/bookings",
                idempotency_key=raw_idem,
                request_hash=request_hash,
                status_code=201,
                response_payload=jsonable_encoder(response_data),
            )
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if raw_idem:
            winner = db.scalar(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.user_id == user.id,
                    IdempotencyRecord.endpoint == "POST:/api/bookings",
                    IdempotencyRecord.idempotency_key == raw_idem,
                )
            )
            if winner:
                if winner.request_hash != request_hash:
                    raise HTTPException(status_code=409, detail="Idempotency-Key was reused with different booking details")
                return JSONResponse(status_code=winner.status_code, content=winner.response_payload)
        raise
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return response_data


@router.post(f"{settings.api_prefix}/bookings/batch", status_code=201)
def create_batch_booking(payload: BatchBookingCreate, background_tasks: BackgroundTasks, db: Session = Depends(get_db), user: User = Depends(require_roles("customer"))):
    if payload.booking_type == "instant":
        scheduled_at = now_utc()
    else:
        scheduled_at = _aware(payload.scheduled_at)
        if scheduled_at <= now_utc():
            raise HTTPException(status_code=422, detail="Choose a future date and time")

    grouped: dict[str, list[tuple[Service, int]]] = {}
    for item in payload.items:
        svc = db.get(Service, item.service_id)
        if not svc or not svc.active:
            raise HTTPException(status_code=404, detail=f"Service {item.service_id} not found")
        grouped.setdefault(svc.worker_category, []).append((svc, item.quantity))

    created: list[Booking] = []
    parent_id: str | None = None
    batch_otps: set[str] = set()
    for idx, (_worker_category, group_items) in enumerate(grouped.items()):
        primary_service = group_items[0][0]
        booking = _create_single_booking(
            db,
            user,
            service=primary_service,
            booking_type=payload.booking_type,
            priority="normal",
            scheduled_at=scheduled_at,
            address=payload.address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            instructions=payload.instructions,
            parent_booking_id=parent_id,
            items=group_items,
            exclude_otps=batch_otps,
        )
        if parent_id is None:
            parent_id = booking.id
        created.append(booking)

    db.commit()
    for booking in created:
        background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {"bookings": _bookings_data(db, created, viewer=user), "count": len(created)}


@router.get(f"{settings.api_prefix}/bookings")
def list_bookings(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = select(Booking).order_by(Booking.created_at.desc())
    if user.organization_id:
        query = query.where(Booking.organization_id == user.organization_id)
    if user.role == "customer":
        query = query.where(Booking.customer_id == user.id)
    elif user.role == "worker":
        offered_ids = select(BookingOffer.booking_id).join(
            WorkerProfile, WorkerProfile.user_id == BookingOffer.worker_id
        ).where(
            BookingOffer.worker_id == user.id,
            BookingOffer.status == "pending",
            WorkerProfile.verification_status == "Approved",
            WorkerProfile.is_available.is_(True),
        )
        query = query.where(or_(Booking.worker_id == user.id, Booking.id.in_(offered_ids)))
    return _bookings_data(db, db.scalars(query).all(), viewer=user)


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}")
def get_booking(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _booking_data(db, _get_booking(db, booking_id, user), viewer=user)


@router.patch(f"{settings.api_prefix}/bookings/{{booking_id}}")
def update_booking(
    booking_id: str,
    payload: BookingUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer", "agency")),
):
    booking = db.scalar(
        select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update()
    )
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if user.organization_id and booking.organization_id != user.organization_id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if user.role == "customer" and booking.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status not in {"pending", "assigned"}:
        raise HTTPException(status_code=409, detail="Only pending or assigned bookings can be updated")

    fields = payload.model_fields_set
    if "scheduled_at" in fields and payload.scheduled_at is not None:
        scheduled_at = _aware(payload.scheduled_at)
        if scheduled_at <= now_utc():
            raise HTTPException(status_code=422, detail="Choose a future date and time")
        booking.scheduled_at = scheduled_at
        booking.booking_type = "scheduled"
    if "address" in fields and payload.address is not None:
        booking.address = payload.address.strip()
    if "instructions" in fields and payload.instructions is not None:
        booking.instructions = payload.instructions

    _event(db, booking, user, "updated", booking.status, booking.status, "Booking details updated")
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking, viewer=user)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/reassign")
def reassign_booking(booking_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update())
    if not booking or (user.role not in {"agency"} and booking.customer_id != user.id):
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending bookings can be reassigned")
    service = db.get(Service, booking.service_id)
    offered = _offer_booking_to_workers(db, booking, service, title="Reassigned service request")
    _event(db, booking, user, "reassigned", "pending", "pending", f"Re-offered to {offered} matching professionals")
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking, viewer=user)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/assign")
def assign_booking(booking_id: str, payload: AssignmentRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db), agency: User = Depends(require_roles("agency"))):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update())
    if not booking or (agency.organization_id and booking.organization_id != agency.organization_id):
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status != "pending" or booking.worker_id:
        raise HTTPException(status_code=409, detail="Booking is no longer available for assignment")
    worker = db.get(User, payload.worker_id)
    profile = db.get(WorkerProfile, payload.worker_id)
    service = db.get(Service, booking.service_id)
    if not worker or not worker.is_active or worker.role != "worker" or not profile or profile.verification_status != "Approved":
        raise HTTPException(status_code=409, detail="Only active, approved workers can be assigned")
    if not profile.is_available:
        raise HTTPException(status_code=409, detail="The worker must be online before receiving an assignment")
    worker_categories = db.scalars(
        select(WorkerServiceCategory.category).where(WorkerServiceCategory.worker_id == worker.id)
    ).all() or [profile.category]
    if service.worker_category.casefold() not in {category.casefold() for category in worker_categories}:
        raise HTTPException(status_code=409, detail="Worker category does not match the service")
    booking.worker_id = worker.id
    booking.status = "assigned"
    _event(db, booking, agency, "assigned", "pending", "assigned", f"Assigned to {worker.name}")
    offer = db.scalar(select(BookingOffer).where(BookingOffer.booking_id == booking.id, BookingOffer.worker_id == worker.id))
    if offer:
        offer.status = "pending"
    else:
        db.add(BookingOffer(booking_id=booking.id, worker_id=worker.id, status="pending"))
    _notify(db, worker.id, "New job assignment", f"{booking.code} · {service.name}", "job_request", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking, viewer=agency)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/accept")
def accept_booking(booking_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update())
    if not booking or (worker.organization_id and booking.organization_id != worker.organization_id):
        raise HTTPException(status_code=404, detail="Booking not found")
    offer = db.scalar(
        select(BookingOffer).where(
            BookingOffer.booking_id == booking.id,
            BookingOffer.worker_id == worker.id,
            BookingOffer.status == "pending",
        ).with_for_update()
    )
    profile = db.get(WorkerProfile, worker.id)
    if not profile or not profile.is_available or profile.verification_status != "Approved":
        raise HTTPException(status_code=409, detail="Go online with an approved profile to accept this request")
    if booking.status == "assigned" and booking.worker_id == worker.id:
        booking.status = "accepted"
        _event(db, booking, worker, "accepted", "assigned", "accepted")
    elif booking.status == "pending" and offer:
        booking.worker_id = worker.id
        booking.status = "accepted"
        offer.status = "accepted"
        other_offers = db.scalars(
            select(BookingOffer).where(
                BookingOffer.booking_id == booking.id,
                BookingOffer.worker_id != worker.id,
                BookingOffer.status == "pending",
            )
        ).all()
        other_worker_ids = [item.worker_id for item in other_offers]
        for item in other_offers:
            item.status = "withdrawn"
        if other_worker_ids:
            db.query(Notification).filter(
                Notification.booking_id == booking.id,
                Notification.user_id.in_(other_worker_ids),
                Notification.kind == "job_request",
            ).delete(synchronize_session=False)
        _event(db, booking, worker, "accepted", "pending", "accepted", "Worker accepted the service request")
    else:
        raise HTTPException(status_code=409, detail="This service request is no longer available")
    _notify(
        db,
        booking.customer_id,
        "Booking Accepted",
        f"{worker.name} accepted your booking {booking.code}.",
        "booking",
        booking.id,
    )
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking, viewer=worker)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/reject")
def reject_booking(booking_id: str, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = _get_booking(db, booking_id, worker)
    offer = db.scalar(
        select(BookingOffer).where(
            BookingOffer.booking_id == booking.id,
            BookingOffer.worker_id == worker.id,
            BookingOffer.status == "pending",
        )
    )
    if booking.status == "pending" and offer:
        offer.status = "declined"
        db.query(Notification).filter(
            Notification.booking_id == booking.id,
            Notification.user_id == worker.id,
            Notification.kind == "job_request",
        ).delete(synchronize_session=False)
        _event(db, booking, worker, "declined", "pending", "pending", "Worker declined the service request")
        db.commit()
        return _booking_data(db, booking, viewer=worker)
    if booking.worker_id != worker.id or booking.status != "assigned":
        raise HTTPException(status_code=409, detail="Only your newly assigned jobs can be rejected")
    if offer:
        offer.status = "declined"
    booking.worker_id = None
    booking.status = "pending"
    _event(db, booking, worker, "rejected", "assigned", "pending", "Worker declined the assignment")
    _notify_agency(db, "Worker declined assignment", f"{worker.name} declined {booking.code}; please reassign it.", "assignment_rejected")
    db.commit()
    return _booking_data(db, booking, viewer=worker)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/cancel")
def cancel_booking_route(
    booking_id: str,
    background_tasks: BackgroundTasks,
    payload: BookingCancelOptionalRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role == "worker":
        return cancel_accepted_booking(booking_id, background_tasks, db, user)
    if user.role not in {"customer", "agency"}:
        raise HTTPException(status_code=403, detail="You do not have access to this operation")

    booking = db.scalar(
        select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update()
    )
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if user.organization_id and booking.organization_id != user.organization_id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if user.role == "customer" and booking.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status not in {"pending", "assigned", "accepted"}:
        raise HTTPException(status_code=409, detail="A booking can only be cancelled before the professional starts travelling")

    previous_status = booking.status
    offers = db.scalars(select(BookingOffer).where(BookingOffer.booking_id == booking.id)).all()
    offered_worker_ids = {offer.worker_id for offer in offers}
    if booking.worker_id:
        offered_worker_ids.add(booking.worker_id)
    for offer in offers:
        if offer.status == "pending":
            offer.status = "withdrawn"
        elif offer.status == "accepted":
            offer.status = "cancelled"
    if offered_worker_ids:
        db.query(Notification).filter(
            Notification.booking_id == booking.id,
            Notification.user_id.in_(offered_worker_ids),
            Notification.kind == "job_request",
        ).delete(synchronize_session=False)

    reason = (payload.reason.strip() if payload and payload.reason else "") or "Cancelled"
    booking.status = "cancelled"
    db.query(BookingLocation).filter(BookingLocation.booking_id == booking.id).delete(synchronize_session=False)
    _event(db, booking, user, "customer_cancelled" if user.role == "customer" else "cancelled", previous_status, "cancelled", reason)
    if booking.worker_id:
        _notify(db, booking.worker_id, "Booking cancelled", f"Booking {booking.code} was cancelled.", "booking", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "location", "data": None})
    return _booking_data(db, booking, viewer=user)


def cancel_accepted_booking(booking_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update())
    if not booking or booking.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status != "accepted":
        raise HTTPException(status_code=409, detail="A booking can only be cancelled before the worker starts travelling")
    previous_worker_id = worker.id
    booking.worker_id = None
    booking.status = "pending"
    accepted_offer = db.scalar(select(BookingOffer).where(BookingOffer.booking_id == booking.id, BookingOffer.worker_id == worker.id))
    if accepted_offer:
        accepted_offer.status = "cancelled"
    _event(db, booking, worker, "worker_cancelled", "accepted", "pending", "Worker is unavailable and cancelled before starting the service")

    service = db.get(Service, booking.service_id)
    offered_count = _offer_booking_to_workers(
        db,
        booking,
        service,
        title="Replacement service request",
        exclude_worker_id=previous_worker_id,
    )
    if not offered_count:
        _notify_agency(db, "Professional unavailable", f"{worker.name} cancelled {booking.code}; please arrange another professional.", "assignment_rejected", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking, viewer=worker)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/customer-cancel")
def cancel_customer_booking(
    booking_id: str,
    payload: BookingCancellationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    customer: User = Depends(require_roles("customer")),
):
    booking = db.scalar(
        select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update()
    )
    if not booking or booking.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status not in {"pending", "assigned", "accepted"}:
        raise HTTPException(status_code=409, detail="A booking can only be cancelled before the professional starts travelling")

    previous_status = booking.status
    offers = db.scalars(select(BookingOffer).where(BookingOffer.booking_id == booking.id)).all()
    offered_worker_ids = {offer.worker_id for offer in offers}
    if booking.worker_id:
        offered_worker_ids.add(booking.worker_id)
    for offer in offers:
        if offer.status == "pending":
            offer.status = "withdrawn"
        elif offer.status == "accepted":
            offer.status = "cancelled"
    if offered_worker_ids:
        db.query(Notification).filter(
            Notification.booking_id == booking.id,
            Notification.user_id.in_(offered_worker_ids),
            Notification.kind == "job_request",
        ).delete(synchronize_session=False)

    booking.status = "cancelled"
    db.query(BookingLocation).filter(BookingLocation.booking_id == booking.id).delete(synchronize_session=False)
    _event(db, booking, customer, "customer_cancelled", previous_status, "cancelled", payload.reason.strip())
    if booking.worker_id:
        _notify(db, booking.worker_id, "Customer cancelled the booking", f"Booking {booking.code} was cancelled by the customer.", "booking", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "location", "data": None})
    return {"booking": _booking_data(db, booking, viewer=customer), "cancellation_fee_amount": 0.0, "currency": "INR"}


@router.patch(f"{settings.api_prefix}/bookings/{{booking_id}}/reschedule")
def reschedule_booking(
    booking_id: str,
    payload: BookingRescheduleRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    customer: User = Depends(require_roles("customer")),
):
    booking = db.scalar(
        select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update()
    )
    if not booking or booking.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.status not in {"pending", "assigned"}:
        raise HTTPException(status_code=409, detail="Only bookings without an accepted professional can be rescheduled")
    scheduled_at = _aware(payload.scheduled_at)
    if scheduled_at <= now_utc():
        raise HTTPException(status_code=422, detail="Choose a future date and time")

    previous_status = booking.status
    previous_worker_id = booking.worker_id
    offers = db.scalars(select(BookingOffer).where(BookingOffer.booking_id == booking.id)).all()
    offered_worker_ids = {offer.worker_id for offer in offers}
    for offer in offers:
        if offer.status == "pending":
            offer.status = "withdrawn"
    if offered_worker_ids:
        db.query(Notification).filter(
            Notification.booking_id == booking.id,
            Notification.user_id.in_(offered_worker_ids),
            Notification.kind == "job_request",
        ).delete(synchronize_session=False)

    booking.worker_id = None
    booking.status = "pending"
    booking.booking_type = "scheduled"
    booking.scheduled_at = scheduled_at
    service = db.get(Service, booking.service_id)
    offered_count = _offer_booking_to_workers(db, booking, service, title="Rescheduled service request")
    if previous_worker_id:
        _notify(
            db,
            previous_worker_id,
            "Booking rescheduled",
            f"Booking {booking.code} was rescheduled and is being offered again.",
            "booking",
            booking.id,
        )
    if not offered_count:
        _notify_agency(db, "Rescheduled booking needs assignment", f"{booking.code} · {service.name} in {booking.address}", "booking", booking.id)
    _event(
        db,
        booking,
        customer,
        "rescheduled",
        previous_status,
        "pending",
        f"Customer reason: {payload.reason.strip()}",
    )
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {"booking": _booking_data(db, booking), "reschedule_fee_amount": 0.0, "currency": "INR"}


def _verify_arrival_otp_value(db: Session, booking: Booking, submitted_otp: str) -> None:
    if booking.booking_otp_verified_at is not None:
        raise HTTPException(status_code=409, detail="Arrival verification has already been completed.")
    if booking.status in {"cancelled", "completed", "closed"}:
        raise HTTPException(status_code=409, detail="Arrival OTP is expired or no longer valid for this booking.")
    if booking.status != "arrived":
        raise HTTPException(status_code=409, detail="Booking is not in Arrived state. Mark yourself as Arrived first.")
    stored_otp = str(booking.booking_otp or "").strip()
    if not stored_otp:
        raise HTTPException(status_code=409, detail="Arrival OTP is not configured for this booking.")
    if booking.booking_otp_attempts >= settings.otp_max_attempts:
        raise HTTPException(status_code=429, detail="Maximum Arrival OTP verification attempts reached. Contact support.")
    if not hmac.compare_digest(submitted_otp.strip(), stored_otp):
        booking.booking_otp_attempts += 1
        try:
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            raise HTTPException(status_code=500, detail="Database update failed. Please try again.") from exc
        remaining = max(0, settings.otp_max_attempts - booking.booking_otp_attempts)
        if remaining == 0:
            raise HTTPException(status_code=429, detail="Invalid OTP. Maximum verification attempts reached.")
        raise HTTPException(status_code=400, detail=f"Invalid OTP. {remaining} attempt(s) remaining.")
    booking.booking_otp_verified_at = now_utc()


def _verify_completion_otp_value(db: Session, booking: Booking, submitted_otp: str) -> None:
    if booking.completion_otp_verified_at is not None or booking.status in {"completed", "closed"}:
        raise HTTPException(status_code=409, detail="Completion OTP has already been verified and cannot be reused")
    if booking.status != "in_progress":
        raise HTTPException(status_code=409, detail="Completion OTP can only be verified while the service is in progress")
    stored_otp = str(booking.completion_otp or "").strip()
    if not stored_otp:
        raise HTTPException(status_code=409, detail="Completion OTP is not configured for this booking")
    if booking.completion_otp_attempts >= settings.otp_max_attempts:
        raise HTTPException(status_code=429, detail="Maximum Completion OTP verification attempts reached. Contact support.")
    if not hmac.compare_digest(submitted_otp.strip(), stored_otp):
        booking.completion_otp_attempts += 1
        db.commit()
        remaining = max(0, settings.otp_max_attempts - booking.completion_otp_attempts)
        if remaining == 0:
            raise HTTPException(status_code=429, detail="Incorrect Completion OTP. Maximum verification attempts reached.")
        raise HTTPException(status_code=400, detail=f"Incorrect Completion OTP. {remaining} attempt(s) remaining.")
    booking.completion_otp_verified_at = now_utc()


@router.patch(f"{settings.api_prefix}/bookings/{{booking_id}}/status")
def update_booking_status(booking_id: str, payload: StatusRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update())
    if not booking or booking.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if payload.status not in ALLOWED_TRANSITIONS.get(booking.status, set()):
        raise HTTPException(status_code=409, detail=f"Status cannot move from {booking.status} to {payload.status}")
    if payload.status == "in_progress" and booking.booking_otp and booking.booking_otp_verified_at is None:
        if payload.otp:
            _verify_arrival_otp_value(db, booking, payload.otp)
            _event(db, booking, worker, "booking_otp_verified", booking.status, "in_progress", "Arrival OTP verified")
        else:
            raise HTTPException(status_code=409, detail="Verify the customer's Arrival OTP before starting the service")
    elif payload.status == "completed" and payload.otp:
        _verify_completion_otp_value(db, booking, payload.otp)
    elif payload.otp:
        _verify_arrival_otp_value(db, booking, payload.otp)
        _event(db, booking, worker, "booking_otp_verified", booking.status, booking.status, "Arrival OTP verified")
    old_status = booking.status
    if payload.status == "completed":
        _ensure_no_pending_charges(db, booking.id)
        db.query(BookingLocation).filter(BookingLocation.booking_id == booking.id).delete(synchronize_session=False)
    if payload.status == "closed":
        db.query(BookingLocation).filter(BookingLocation.booking_id == booking.id).delete(synchronize_session=False)
    booking.status = payload.status
    _event(db, booking, worker, "status_changed", old_status, booking.status, payload.note)
    if payload.status == "completed":
        _notify(
            db,
            booking.customer_id,
            "Service Completed",
            f"Your service for {booking.code} has been completed.",
            "booking",
            booking.id,
        )
    if payload.status in {"completed", "closed"}:
        from app.services.conversation_memory import archive_booking_conversations
        archive_booking_conversations(db, booking.id)
    db.commit()
    db.refresh(booking)
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    if payload.status in {"completed", "closed"}:
        background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "location", "data": None})
    return _booking_data(db, booking, viewer=worker)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/verify-otp")
def verify_booking_otp(
    booking_id: str,
    payload: OtpVerificationPayload,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles("worker")),
):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update())
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.worker_id != worker.id:
        raise HTTPException(status_code=403, detail="Worker not assigned to this booking")

    if payload.kind == "completion":
        _verify_completion_otp_value(db, booking, payload.otp)
        _ensure_no_pending_charges(db, booking.id)
        db.query(BookingLocation).filter(BookingLocation.booking_id == booking.id).delete(synchronize_session=False)
        booking.status = "completed"
        _event(db, booking, worker, "otp_completed", "in_progress", "completed", "Completed with customer Completion OTP verification")
        _notify(
            db,
            booking.customer_id,
            "Service Completed",
            f"Your service for {booking.code} has been completed.",
            "booking",
            booking.id,
        )
        from app.services.conversation_memory import archive_booking_conversations
        archive_booking_conversations(db, booking.id)
        try:
            db.commit()
            db.refresh(booking)
        except SQLAlchemyError as exc:
            db.rollback()
            raise HTTPException(status_code=500, detail="Database update failed while completing booking.") from exc
        background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
        background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "location", "data": None})
        response = _booking_data(db, booking, viewer=worker)
        response.update({
            "verified": True,
            "booking_id": booking.id,
            "otp_kind": "completion",
            "message": "Completion OTP verified. Service marked as Completed.",
        })
        return response

    _verify_arrival_otp_value(db, booking, payload.otp)
    booking.status = "in_progress"
    _event(db, booking, worker, "booking_otp_verified", "arrived", "arrived", "Arrival OTP verified")
    _event(db, booking, worker, "status_changed", "arrived", "in_progress", "Service started after Arrival OTP verification")
    try:
        db.commit()
        db.refresh(booking)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Database update failed while verifying Arrival OTP.") from exc
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    response = _booking_data(db, booking, viewer=worker)
    response.update({
        "verified": True,
        "booking_id": booking.id,
        "otp_kind": "booking",
        "message": "Arrival OTP verified successfully. Booking is now In Progress.",
    })
    return response


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/platform-fee/confirm")
def confirm_platform_fee(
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
        raise HTTPException(status_code=403, detail="Only the assigned worker can confirm the platform fee")
    if booking.status not in {"completed", "closed"}:
        raise HTTPException(status_code=409, detail="Platform fee can only be confirmed after the booking is completed")
    if booking.platform_fee_saved_at is None or booking.platform_fee_amount is None:
        raise HTTPException(status_code=409, detail="Admin must enter and save the platform fee before confirmation")

    if booking.platform_fee_confirmed_at is None:
        booking.platform_fee_confirmed_at = now_utc()
        booking.platform_fee_confirmed_by = worker.id
        _base, _approved, _addons, fee_val, total_payable = _booking_billing_totals(db, booking)
        _event(
            db,
            booking,
            worker,
            "platform_fee_confirmed",
            booking.status,
            booking.status,
            f"Worker confirmed platform fee ₹{int(fee_val or 0):,}; total payable ₹{total_payable:,.0f}",
        )
        _notify_agency(
            db,
            "Platform fee confirmed by worker",
            f"{booking.code} platform fee ₹{int(fee_val or 0):,} confirmed by worker.",
            "payment",
            booking.id,
        )
        db.commit()
        db.refresh(booking)
        background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking, viewer=worker)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/no-show")
def report_no_show(
    booking_id: str,
    payload: NoShowReportRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("customer", "worker")),
):
    booking = _get_booking(db, booking_id, user)
    if booking.status not in {"assigned", "accepted", "on_the_way", "arrived"}:
        raise HTTPException(status_code=409, detail="No-show can only be reported before service begins")
    booking.no_show_reported_by = user.role
    _event(db, booking, user, "no_show_reported", booking.status, booking.status, f"{user.role} reported no-show: {payload.reason}")
    _notify_agency(db, "No-show reported", f"{booking.code} · Reported by {user.name} ({user.role}): {payload.reason}", "complaint", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking, viewer=user)


def _location_payload(booking: Booking, location: BookingLocation, lat: float | None = None, lon: float | None = None) -> dict:
    cur_lat = float(location.latitude) if lat is None else lat
    cur_lon = float(location.longitude) if lon is None else lon
    distance_km = None
    eta_minutes = None
    if booking.service_latitude is not None and booking.service_longitude is not None:
        distance_km = round(_haversine_km(cur_lat, cur_lon, float(booking.service_latitude), float(booking.service_longitude)), 2)
        eta_minutes = max(3, int(round((distance_km / 22.0) * 60)))
    return {
        "booking_id": booking.id,
        "latitude": cur_lat,
        "longitude": cur_lon,
        "accuracy_m": float(location.accuracy_m) if location.accuracy_m is not None else None,
        "distance_km": distance_km,
        "eta_minutes": eta_minutes,
        "updated_at": location.updated_at.isoformat() if hasattr(location.updated_at, "isoformat") else str(location.updated_at),
    }


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/location")
async def update_location(booking_id: str, payload: LocationUpdate, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = _get_booking(db, booking_id, worker)
    if booking.worker_id != worker.id or booking.status not in {"accepted", "on_the_way", "arrived", "in_progress"}:
        raise HTTPException(status_code=409, detail="Location can only be shared by the assigned worker during an active job")
    location = db.get(BookingLocation, booking.id)
    if not location:
        location = BookingLocation(booking_id=booking.id, worker_id=worker.id, latitude=payload.latitude, longitude=payload.longitude, accuracy_m=payload.accuracy_m)
        db.add(location)
    else:
        location.latitude = payload.latitude
        location.longitude = payload.longitude
        location.accuracy_m = payload.accuracy_m
        location.updated_at = now_utc()
    db.commit()
    db.refresh(location)
    data = _location_payload(booking, location, lat=payload.latitude, lon=payload.longitude)
    await booking_sockets.publish(booking.id, {"type": "location", "data": data})
    return data


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}/location")
def get_location(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    booking = _get_booking(db, booking_id, user)
    if booking.status not in {"accepted", "on_the_way", "arrived", "in_progress"}:
        return {"booking_id": booking.id, "location": None}
    location = db.get(BookingLocation, booking.id)
    if not location:
        return {"booking_id": booking.id, "location": None}
    return _location_payload(booking, location)


@router.delete(f"{settings.api_prefix}/bookings/{{booking_id}}/location")
async def stop_location_sharing(booking_id: str, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = _get_booking(db, booking_id, worker)
    if booking.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    db.query(BookingLocation).filter(BookingLocation.booking_id == booking.id).delete(synchronize_session=False)
    db.commit()
    await booking_sockets.publish(booking.id, {"type": "location", "data": None})
    return {"booking_id": booking.id, "location": None}


@router.websocket(f"{settings.api_prefix}/ws/bookings/{{booking_id}}/location")
async def booking_location_socket(websocket: WebSocket, booking_id: str, token: str | None = None, db: Session = Depends(get_db)):
    resolved_booking_id = booking_id
    try:
        resolved_token = (token or "").strip()
        if not resolved_token:
            auth_header = websocket.headers.get("authorization")
            if auth_header and auth_header.lower().startswith("bearer "):
                resolved_token = auth_header[7:].strip()
        if not resolved_token:
            cookie_token = (websocket.cookies.get(AUTH_COOKIE_NAME) or "").strip()
            if cookie_token and cookie_token.lower() not in {"null", "undefined"}:
                resolved_token = cookie_token
        if not resolved_token:
            await websocket.close(code=1008)
            return
        payload = decode_access_token(resolved_token)
        user = db.get(User, payload["sub"])
        booking = db.get(Booking, booking_id) or db.scalar(select(Booking).where(Booking.code == booking_id))
        if not user or not user.is_active or not booking or (user.organization_id and booking.organization_id != user.organization_id) or (user.role != "agency" and user.id not in {booking.customer_id, booking.worker_id}):
            await websocket.close(code=1008)
            return
        resolved_booking_id = booking.id
        current = db.get(BookingLocation, booking.id)
        initial_loc = (
            _location_payload(booking, current)
            if current and booking.status in {"accepted", "on_the_way", "arrived", "in_progress"}
            else None
        )
        db.close()
        await booking_sockets.connect(booking.id, websocket)
        if initial_loc is not None:
            await websocket.send_json({"type": "location", "data": initial_loc})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except HTTPException:
        await websocket.close(code=1008)
    finally:
        booking_sockets.disconnect(resolved_booking_id, websocket)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/work-photos", status_code=201)
async def upload_work_photo(
    booking_id: str,
    phase: str = Form(...),
    caption: str = Form(default=""),
    materials_used: str = Form(default=""),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles("worker")),
):
    if phase not in {"before", "after"}:
        raise HTTPException(status_code=422, detail="Phase must be 'before' or 'after'")
    booking = _get_booking(db, booking_id, worker)
    if booking.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    suffix = Path(file.filename or "").suffix.lower()
    expected = ALLOWED_PHOTO_TYPES.get(suffix)
    if not expected or file.content_type != expected[0]:
        raise HTTPException(status_code=415, detail="Upload a JPG, PNG, or WebP work photo")
    content = await file.read(settings.max_upload_bytes + 1)
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Photos must be 5 MB or smaller")
    if not content.startswith(expected[1]):
        raise HTTPException(status_code=415, detail="Uploaded photo content does not match its file type")
    filename = f"work-{booking.id}-{phase}-{token_hex(8)}{suffix}"
    path = Path(settings.upload_dir).resolve() / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    row = BookingWorkPhoto(
        booking_id=booking.id,
        worker_id=worker.id,
        phase=phase,
        caption=caption.strip()[:500],
        materials_used=materials_used.strip()[:500],
        storage_path=filename,
        content_type=expected[0],
    )
    db.add(row)
    db.flush()
    db.commit()
    return {
        "id": row.id, "phase": row.phase, "caption": row.caption,
        "materials_used": row.materials_used, "url": f"{settings.api_prefix}/work-photos/{row.id}",
        "created_at": row.created_at,
    }


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}/work-photos")
def list_work_photos(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    booking = _get_booking(db, booking_id, user)
    rows = db.scalars(select(BookingWorkPhoto).where(BookingWorkPhoto.booking_id == booking.id).order_by(BookingWorkPhoto.created_at)).all()
    return [{"id": p.id, "phase": p.phase, "caption": p.caption, "materials_used": p.materials_used, "url": f"{settings.api_prefix}/work-photos/{p.id}", "created_at": p.created_at} for p in rows]


@router.get(f"{settings.api_prefix}/work-photos/{{photo_id}}")
def get_work_photo(photo_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    photo = db.get(BookingWorkPhoto, photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")
    _get_booking(db, photo.booking_id, user)
    path = Path(settings.upload_dir).resolve() / Path(photo.storage_path).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Photo file is unavailable")
    return StreamingResponse(path.open("rb"), media_type=photo.content_type, headers={"X-Content-Type-Options": "nosniff"})


def _assert_chat_participant(booking: Booking, user: User) -> None:
    if user.role == "agency":
        return
    if user.id == booking.customer_id:
        return
    if booking.worker_id is not None and user.id == booking.worker_id:
        return
    raise HTTPException(status_code=403, detail="You do not have access to this booking conversation")


def _serialize_booking_message(row: BookingMessage, sender: User | None, viewer_id: str | None = None) -> dict:
    return {
        "id": row.id,
        "booking_id": row.booking_id,
        "sender_id": row.sender_id,
        "sender_name": sender.name if sender else "User",
        "sender_role": sender.role if sender else "user",
        "message": row.message,
        "read_at": row.read_at,
        "is_unread": bool(row.read_at is None and viewer_id is not None and row.sender_id != viewer_id),
        "created_at": row.created_at,
    }


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}/messages")
def list_booking_messages(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    booking = _get_booking(db, booking_id, user)
    _assert_chat_participant(booking, user)
    rows = db.scalars(select(BookingMessage).where(BookingMessage.booking_id == booking.id).order_by(BookingMessage.created_at)).all()
    sender_ids = {r.sender_id for r in rows}
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(sender_ids))).all()} if sender_ids else {}
    return [_serialize_booking_message(r, users.get(r.sender_id), viewer_id=user.id) for r in rows]


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/messages", status_code=201)
def send_booking_message(
    booking_id: str,
    payload: BookingMessageCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    booking = _get_booking(db, booking_id, user)
    _assert_chat_participant(booking, user)
    if booking.worker_id is None or booking.status in {"pending", "assigned"}:
        raise HTTPException(status_code=409, detail="Chat is available once a worker accepts this booking")
    if booking.status == "cancelled":
        raise HTTPException(status_code=409, detail="Messaging is disabled for cancelled bookings")

    row = BookingMessage(booking_id=booking.id, sender_id=user.id, message=payload.message.strip())
    db.add(row)
    other_id = booking.worker_id if user.id == booking.customer_id else None
    if other_id:
        _notify(db, other_id, f"Message on {booking.code}", f"{user.name}: {payload.message.strip()[:120]}", "booking", booking.id)
    db.commit()
    db.refresh(row)
    serialized = _serialize_booking_message(row, user, viewer_id=user.id)
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_message", "data": serialized})
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return serialized


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/messages/read")
def mark_booking_messages_read(
    booking_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    booking = _get_booking(db, booking_id, user)
    _assert_chat_participant(booking, user)
    unread_rows = db.scalars(
        select(BookingMessage).where(
            BookingMessage.booking_id == booking.id,
            BookingMessage.sender_id != user.id,
            BookingMessage.read_at.is_(None),
        )
    ).all()
    if unread_rows:
        ts = now_utc()
        for row in unread_rows:
            row.read_at = ts
        db.commit()
        background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {"unread_count": 0}


def _classify_complaint(description: str) -> str:
    text = description.casefold()
    if any(word in text for word in ("charge", "bill", "invoice", "refund", "overcharge", "price", "payment", "cash")):
        return "Billing & Charges"
    if any(word in text for word in ("late", "delay", "rude", "behav", "no-show", "absent", "didn't arrive")):
        return "Punctuality & Conduct"
    if any(word in text for word in ("damage", "broken", "unsafe", "leak again", "not working", "incomplete", "quality")):
        return "Service Quality"
    return "General Support"


@router.post(f"{settings.api_prefix}/complaints", status_code=201)
def create_complaint(payload: ComplaintCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    against_id = payload.against_user_id
    booking_id = None
    if payload.booking_id:
        booking = _get_booking(db, payload.booking_id, user)
        booking_id = booking.id
        if not against_id:
            against_id = booking.worker_id if user.id == booking.customer_id else booking.customer_id
    classification = _classify_complaint(payload.description)
    row = Complaint(
        booking_id=booking_id,
        reporter_id=user.id,
        against_user_id=against_id,
        kind=payload.kind,
        category=payload.category.strip(),
        severity=payload.severity,
        description=payload.description.strip(),
        ai_classification=classification,
        status="open",
    )
    db.add(row)
    _notify_agency(db, f"New {payload.kind} ({classification})", f"{user.name}: {payload.description.strip()[:120]}", "complaint", booking_id)
    db.commit()
    return {
        "id": row.id, "booking_id": row.booking_id, "kind": row.kind, "category": row.category,
        "severity": row.severity, "description": row.description, "ai_classification": row.ai_classification,
        "status": row.status, "created_at": row.created_at,
    }


@router.get(f"{settings.api_prefix}/complaints")
def list_my_complaints(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = select(Complaint).order_by(Complaint.created_at.desc())
    if user.role != "agency":
        query = query.where(Complaint.reporter_id == user.id)
    rows = db.scalars(query).all()
    return [
        {
            "id": r.id, "booking_id": r.booking_id, "kind": r.kind, "category": r.category,
            "severity": r.severity, "description": r.description, "ai_classification": r.ai_classification,
            "status": r.status, "resolution_note": r.resolution_note, "created_at": r.created_at, "resolved_at": r.resolved_at,
        }
        for r in rows
    ]


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/charges", status_code=201)
def create_charge(booking_id: str, payload: ChargeCreate, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = _get_booking(db, booking_id, worker)
    if booking.worker_id != worker.id or booking.status != "in_progress":
        raise HTTPException(status_code=409, detail="Additional charges are allowed only during your in-progress service")
    amount = round(sum(item.quantity * item.unit_price for item in payload.items) + payload.labour_amount, 2)
    if amount <= 0:
        raise HTTPException(status_code=422, detail="Add a material or labour amount greater than zero")
    row = ChargeRequest(booking_id=booking.id, worker_id=worker.id, description=payload.description, items=[item.model_dump() for item in payload.items], labour_amount=payload.labour_amount, requested_amount=amount, status="pending")
    db.add(row)
    db.flush()
    _notify(db, booking.customer_id, "Additional work needs approval", f"{booking.code}: {payload.description} · ₹{amount:,.2f}", "charge", booking.id)
    db.commit()
    return {"id": row.id, "booking_id": booking.id, "description": row.description, "items": row.items, "labour_amount": float(row.labour_amount), "requested_amount": float(row.requested_amount), "status": row.status, "created_at": row.created_at}


@router.patch(f"{settings.api_prefix}/charges/{{charge_id}}/decision")
def decide_charge(charge_id: str, payload: ChargeDecision, db: Session = Depends(get_db), customer: User = Depends(require_roles("customer"))):
    charge = db.scalar(select(ChargeRequest).where(ChargeRequest.id == charge_id).with_for_update())
    if not charge:
        raise HTTPException(status_code=404, detail="Charge request not found")
    booking = _get_booking(db, charge.booking_id, customer)
    if booking.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Charge request not found")
    if charge.status != "pending":
        raise HTTPException(status_code=409, detail="This charge request has already been decided")
    charge.status = payload.decision
    charge.decision_note = payload.note
    charge.decided_at = now_utc()
    _notify(db, charge.worker_id, f"Additional charge {payload.decision}", f"Customer {payload.decision} the request for {booking.code}.", "charge_decision", booking.id)
    db.commit()
    return {"id": charge.id, "status": charge.status, "requested_amount": float(charge.requested_amount), "decided_at": charge.decided_at}


ACTIVE_TRACKING_STATUSES = {"accepted", "on_the_way", "arrived", "in_progress"}


def _masked_service_location(address: str) -> str:
    parts = [part.strip() for part in (address or "").split(",") if part.strip()]
    if len(parts) >= 2:
        return ", ".join(parts[-2:])
    if len(parts) == 1:
        cleaned = re.sub(r"^\s*[#\w-]*\d+[a-zA-Z0-9/\-]*\s+", "", parts[0]).strip()
        return cleaned or "Service area"
    return "Service area"


def _share_link_response(share: BookingShareLink, booking: Booking) -> dict:
    return {
        "active": True,
        "share_token": share.token,
        "share_path": f"/track/{share.token}",
        "deep_link": f"dailyutility://track/{share.token}",
        "booking_code": booking.code,
        "expires_at": share.expires_at,
        "created_at": share.created_at,
    }


def _validate_share_link(db: Session, share_token: str) -> tuple[BookingShareLink, Booking]:
    cleaned = share_token.strip()
    if not cleaned or len(cleaned) > 128:
        raise HTTPException(status_code=404, detail="This tracking link is invalid or no longer available.")
    share = db.scalar(select(BookingShareLink).where(BookingShareLink.token == cleaned))
    if not share:
        raise HTTPException(status_code=404, detail="This tracking link is invalid or no longer available.")
    if share.revoked_at is not None:
        raise HTTPException(status_code=410, detail="This share link has been revoked by the booking owner.")
    if _aware(share.expires_at) <= now_utc():
        raise HTTPException(status_code=410, detail="This share link has expired.")
    booking = db.get(Booking, share.booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    return share, booking


def _public_tracking_payload(db: Session, share: BookingShareLink, booking: Booking) -> dict:
    service = db.get(Service, booking.service_id)
    show_worker = bool(booking.worker_id and booking.status not in {"pending", "assigned"})
    worker_payload = None
    if show_worker and booking.worker_id:
        worker = db.get(User, booking.worker_id)
        worker_profile = db.get(WorkerProfile, booking.worker_id)
        avg_r, rev_cnt = db.execute(
            select(func.avg(Review.rating), func.count(Review.id)).where(Review.worker_id == booking.worker_id)
        ).first() or (None, 0)
        if worker:
            worker_payload = {
                "name": worker.name,
                "category": (worker_profile.category if worker_profile else None) or (service.worker_category if service else ""),
                "verified": bool(worker_profile and worker_profile.verification_status == "Approved" and worker.is_verified),
                "rating": round(float(avg_r), 1) if avg_r is not None and int(rev_cnt or 0) > 0 else None,
                "review_count": int(rev_cnt or 0),
                "avatar_url": (
                    f"{settings.api_prefix}/track/{share.token}/worker-avatar"
                    if (worker_profile and worker_profile.profile_photo_path)
                    else None
                ),
            }

    location_payload = None
    if booking.status in ACTIVE_TRACKING_STATUSES:
        location = db.get(BookingLocation, booking.id)
        if location:
            full_loc = _location_payload(booking, location)
            location_payload = {k: v for k, v in full_loc.items() if k != "booking_id"}

    return {
        "booking_code": booking.code,
        "service_name": service.name if service else "Service",
        "service_category": service.category if service else "",
        "status": booking.status,
        "booking_type": booking.booking_type,
        "scheduled_at": booking.scheduled_at,
        "service_location": _masked_service_location(booking.address),
        "worker": worker_payload,
        "tracking_active": bool(booking.status in ACTIVE_TRACKING_STATUSES and location_payload is not None),
        "location": location_payload,
        "updated_at": booking.updated_at,
        "expires_at": share.expires_at,
    }


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}/share-link")
def get_booking_share_link(
    booking_id: str,
    db: Session = Depends(get_db),
    customer: User = Depends(require_roles("customer")),
):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)))
    if not booking or booking.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    now = now_utc()
    existing = db.scalar(
        select(BookingShareLink)
        .where(
            BookingShareLink.booking_id == booking.id,
            BookingShareLink.revoked_at.is_(None),
            BookingShareLink.expires_at > now,
        )
        .order_by(BookingShareLink.created_at.desc())
        .limit(1)
    )
    if not existing:
        return {"active": False, "booking_code": booking.code}
    return _share_link_response(existing, booking)


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/share-link")
async def create_booking_share_link(
    booking_id: str,
    payload: BookingShareRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    customer: User = Depends(require_roles("customer")),
):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)))
    if not booking or booking.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Booking not found")

    now = now_utc()
    regenerate = bool(payload and payload.regenerate)
    if not regenerate:
        existing = db.scalar(
            select(BookingShareLink)
            .where(
                BookingShareLink.booking_id == booking.id,
                BookingShareLink.revoked_at.is_(None),
                BookingShareLink.expires_at > now,
            )
            .order_by(BookingShareLink.created_at.desc())
            .limit(1)
        )
        if existing:
            return _share_link_response(existing, booking)

    active_links = db.scalars(
        select(BookingShareLink).where(
            BookingShareLink.booking_id == booking.id,
            BookingShareLink.revoked_at.is_(None),
        )
    ).all()
    for link in active_links:
        link.revoked_at = now

    share = BookingShareLink(
        booking_id=booking.id,
        created_by=customer.id,
        token=token_urlsafe(32),
        expires_at=now + timedelta(days=7),
    )
    db.add(share)
    db.commit()
    db.refresh(share)
    if regenerate:
        await booking_sockets.revoke_public(booking.id)
    return _share_link_response(share, booking)


@router.delete(f"{settings.api_prefix}/bookings/{{booking_id}}/share-link")
async def revoke_booking_share_link(
    booking_id: str,
    db: Session = Depends(get_db),
    customer: User = Depends(require_roles("customer")),
):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)))
    if not booking or booking.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Booking not found")

    now = now_utc()
    active_links = db.scalars(
        select(BookingShareLink).where(
            BookingShareLink.booking_id == booking.id,
            BookingShareLink.revoked_at.is_(None),
        )
    ).all()
    for link in active_links:
        link.revoked_at = now
    db.commit()
    await booking_sockets.revoke_public(booking.id)
    return {"revoked": True}


@router.get(f"{settings.api_prefix}/track/{{share_token}}")
def get_public_booking_tracking(share_token: str, response: Response, db: Session = Depends(get_db)):
    share, booking = _validate_share_link(db, share_token)
    response.headers["Cache-Control"] = "private, no-store"
    return _public_tracking_payload(db, share, booking)


@router.get(f"{settings.api_prefix}/track/{{share_token}}/worker-avatar")
def get_public_tracked_worker_avatar(share_token: str, db: Session = Depends(get_db)):
    _share, booking = _validate_share_link(db, share_token)
    if not booking.worker_id or booking.status in {"pending", "assigned"}:
        raise HTTPException(status_code=404, detail="Profile photo not available")
    profile = db.get(WorkerProfile, booking.worker_id)
    if not profile or not profile.profile_photo_path:
        raise HTTPException(status_code=404, detail="Profile photo not found")
    path = Path(settings.upload_dir).resolve() / Path(profile.profile_photo_path).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Profile photo unavailable")
    media_type = ALLOWED_PHOTO_TYPES.get(path.suffix.lower(), ("image/jpeg", b""))[0]
    return StreamingResponse(
        path.open("rb"),
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.websocket(f"{settings.api_prefix}/ws/track/{{share_token}}")
async def public_booking_tracking_socket(websocket: WebSocket, share_token: str, db: Session = Depends(get_db)):
    resolved_booking_id: str | None = None
    try:
        try:
            _share, booking = _validate_share_link(db, share_token)
        except HTTPException:
            await websocket.close(code=1008)
            return
        resolved_booking_id = booking.id
        current = db.get(BookingLocation, booking.id)
        initial_loc = (
            {k: v for k, v in _location_payload(booking, current).items() if k != "booking_id"}
            if current and booking.status in ACTIVE_TRACKING_STATUSES
            else None
        )
        db.close()
        await booking_sockets.connect(booking.id, websocket, public=True)
        if initial_loc is not None:
            await websocket.send_json({"type": "location", "data": initial_loc})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        if resolved_booking_id:
            booking_sockets.disconnect(resolved_booking_id, websocket)
