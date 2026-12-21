import hashlib
import json

from fastapi import APIRouter, BackgroundTasks, Body, Header
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _bookings_data, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _offer_booking_to_workers
from app.schemas import BookingCancelOptionalRequest, BookingUpdate

router = APIRouter()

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
    code = f"WC-{datetime.now(timezone.utc):%y%m%d}-{token_hex(3).upper()}"
    booking = Booking(
        code=code,
        customer_id=user.id,
        organization_id=user.organization_id,
        service_id=service.id,
        scheduled_at=scheduled_at,
        booking_type=payload.booking_type,
        address=payload.address.strip(),
        service_latitude=payload.latitude,
        service_longitude=payload.longitude,
        instructions=payload.instructions,
        base_amount=0 if service.is_free else service.base_price,
        status="pending",
    )
    db.add(booking)
    db.flush()
    _event(db, booking, user, "created", None, "pending", "Customer created the booking")
    title = "Instant service request" if payload.booking_type == "instant" else "New service request"
    offered_count = _offer_booking_to_workers(db, booking, service, title=title)
    if not offered_count:
        _notify_agency(db, "New booking needs assignment", f"{code} · {service.name} in {booking.address}", "booking", booking.id)
    else:
        _notify_agency(db, "Service request sent to professionals", f"{code} · {service.name} in {booking.address}", "booking", booking.id)
    _notify(db, user.id, "Booking request received", f"We received your {service.name} request {code} and are finding an available professional.", "booking", booking.id)
    response_data = _booking_data(db, booking)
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
            WorkerProfile.is_available.is_(True),
        )
        query = query.where(or_(Booking.worker_id == user.id, Booking.id.in_(offered_ids)))
    return _bookings_data(db, db.scalars(query).all())


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}")
def get_booking(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _booking_data(db, _get_booking(db, booking_id, user))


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
    return _booking_data(db, booking)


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
    _notify(db, booking.customer_id, "Professional assigned", f"{worker.name} has been assigned to your {service.name} booking.", "booking", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking)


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
    _notify(db, booking.customer_id, "Booking accepted", f"{worker.name} accepted booking {booking.code}.", "booking", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking)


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
        return _booking_data(db, booking)
    if booking.worker_id != worker.id or booking.status != "assigned":
        raise HTTPException(status_code=409, detail="Only your newly assigned jobs can be rejected")
    if offer:
        offer.status = "declined"
    booking.worker_id = None
    booking.status = "pending"
    _event(db, booking, worker, "rejected", "assigned", "pending", "Worker declined the assignment")
    _notify_agency(db, "Worker declined assignment", f"{worker.name} declined {booking.code}; please reassign it.", "assignment_rejected")
    db.commit()
    return _booking_data(db, booking)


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
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this operation")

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
    _event(db, booking, user, "customer_cancelled" if user.role == "customer" else "cancelled", previous_status, "cancelled", reason)
    _notify(db, booking.customer_id, "Booking cancelled", f"Booking {booking.code} was cancelled. Cancellation fee: ₹0.", "booking", booking.id)
    if booking.worker_id:
        _notify(db, booking.worker_id, "Booking cancelled", f"Booking {booking.code} was cancelled.", "booking", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking)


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
    _notify(db, booking.customer_id, "Professional cancelled the booking", f"{worker.name} is unavailable for booking {booking.code}. We are finding another professional.", "booking", booking.id)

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
    return _booking_data(db, booking)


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
    _event(db, booking, customer, "customer_cancelled", previous_status, "cancelled", payload.reason.strip())
    _notify(db, customer.id, "Booking cancelled", f"Booking {booking.code} was cancelled. Cancellation fee: ₹0.", "booking", booking.id)
    if booking.worker_id:
        _notify(db, booking.worker_id, "Customer cancelled the booking", f"Booking {booking.code} was cancelled by the customer.", "booking", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {"booking": _booking_data(db, booking), "cancellation_fee_amount": 0.0, "currency": "INR"}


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
    _notify(
        db,
        customer.id,
        "Booking rescheduled",
        f"Booking {booking.code} is scheduled for {scheduled_at.isoformat()}. Rescheduling fee: ₹0.",
        "booking",
        booking.id,
    )
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return {"booking": _booking_data(db, booking), "reschedule_fee_amount": 0.0, "currency": "INR"}


@router.patch(f"{settings.api_prefix}/bookings/{{booking_id}}/status")
def update_booking_status(booking_id: str, payload: StatusRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_id, Booking.code == booking_id)).with_for_update())
    if not booking or booking.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if payload.status not in ALLOWED_TRANSITIONS.get(booking.status, set()):
        raise HTTPException(status_code=409, detail=f"Status cannot move from {booking.status} to {payload.status}")
    old_status = booking.status
    if payload.status == "completed":
        _issue_invoice(db, booking)
    booking.status = payload.status
    _event(db, booking, worker, "status_changed", old_status, booking.status, payload.note)
    if payload.status in {"on_the_way", "arrived", "in_progress"}:
        title = {"on_the_way": "Professional is on the way", "arrived": "Professional has arrived", "in_progress": "Service started"}[payload.status]
        _notify(db, booking.customer_id, title, f"Booking {booking.code} is now {payload.status.replace('_', ' ')}.", "booking", booking.id)
    elif payload.status == "completed":
        _notify(db, booking.customer_id, "Service completed; e-bill ready", f"Invoice for {booking.code} is ready. Payment is currently unpaid.", "invoice", booking.id)
    elif payload.status == "closed":
        _notify(db, booking.customer_id, "Job closed", f"Booking {booking.code} has been closed.", "booking", booking.id)
    db.commit()
    background_tasks.add_task(booking_sockets.publish, booking.id, {"type": "booking_update"})
    return _booking_data(db, booking)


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
    data = {"booking_id": booking.id, "latitude": payload.latitude, "longitude": payload.longitude, "accuracy_m": payload.accuracy_m, "updated_at": now_utc().isoformat()}
    await booking_sockets.publish(booking.id, {"type": "location", "data": data})
    return data


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}/location")
def get_location(booking_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    booking = _get_booking(db, booking_id, user)
    location = db.get(BookingLocation, booking.id)
    if not location:
        return {"booking_id": booking.id, "location": None}
    return {"booking_id": booking.id, "latitude": float(location.latitude), "longitude": float(location.longitude), "accuracy_m": float(location.accuracy_m) if location.accuracy_m is not None else None, "updated_at": location.updated_at}


@router.websocket(f"{settings.api_prefix}/ws/bookings/{{booking_id}}/location")
async def booking_location_socket(websocket: WebSocket, booking_id: str, token: str | None = None):
    db = SessionLocal()
    resolved_booking_id = booking_id
    try:
        resolved_token = token
        if not resolved_token:
            auth_header = websocket.headers.get("authorization")
            if auth_header and auth_header.lower().startswith("bearer "):
                resolved_token = auth_header[7:].strip()
        if not resolved_token:
            await websocket.close(code=1008)
            return
        payload = decode_access_token(resolved_token)
        user = db.get(User, payload["sub"])
        booking = db.get(Booking, booking_id) or db.scalar(select(Booking).where(Booking.code == booking_id))
        if (
            not user
            or not user.is_active
            or not booking
            or (user.organization_id and booking.organization_id != user.organization_id)
            or (user.role != "agency" and user.id not in {booking.customer_id, booking.worker_id})
        ):
            await websocket.close(code=1008)
            return
        resolved_booking_id = booking.id
        await booking_sockets.connect(booking.id, websocket)
        current = db.get(BookingLocation, booking.id)
        if current:
            await websocket.send_json({"type": "location", "data": {"booking_id": booking.id, "latitude": float(current.latitude), "longitude": float(current.longitude), "updated_at": current.updated_at.isoformat()}})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except HTTPException:
        await websocket.close(code=1008)
    finally:
        booking_sockets.disconnect(resolved_booking_id, websocket)
        db.close()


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
