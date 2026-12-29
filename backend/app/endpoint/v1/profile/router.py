from sqlalchemy.exc import IntegrityError
from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _get_booking, _notify, _user_data, _users_data
from app.schemas import DeviceTokenCreate, UserLocationUpdate, WorkerAvailabilityUpdate

router = APIRouter()


@router.get(f"{settings.api_prefix}/profile/location")
def get_user_location(user: User = Depends(get_current_user)):
    if user.location_latitude is None and user.location_longitude is None and not user.location_address:
        return None
    return {
        "latitude": float(user.location_latitude) if user.location_latitude is not None else None,
        "longitude": float(user.location_longitude) if user.location_longitude is not None else None,
        "address": user.location_address or "",
        "updated_at": user.location_updated_at.isoformat() if user.location_updated_at else None,
    }


@router.put(f"{settings.api_prefix}/profile/location")
def update_user_location(payload: UserLocationUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.location_latitude = payload.latitude
    user.location_longitude = payload.longitude
    user.location_address = payload.address
    user.location_updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return {
        "latitude": float(user.location_latitude) if user.location_latitude is not None else None,
        "longitude": float(user.location_longitude) if user.location_longitude is not None else None,
        "address": user.location_address or "",
        "updated_at": user.location_updated_at.isoformat() if user.location_updated_at else None,
    }


@router.delete(f"{settings.api_prefix}/profile/location", status_code=204)
def delete_user_location(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.location_latitude = None
    user.location_longitude = None
    user.location_address = None
    user.location_updated_at = None
    db.commit()


@router.get(f"{settings.api_prefix}/profile/worker-location")
def get_worker_profile_location(db: Session = Depends(get_db), user: User = Depends(require_roles("worker"))):
    location = db.get(WorkerProfileLocation, user.id)
    return {
        "latitude": float(location.latitude) if location else None,
        "longitude": float(location.longitude) if location else None,
    }


@router.put(f"{settings.api_prefix}/profile/worker-location")
def update_worker_profile_location(payload: WorkerProfileLocationUpdate, db: Session = Depends(get_db), user: User = Depends(require_roles("worker"))):
    location = db.get(WorkerProfileLocation, user.id)
    if location:
        location.latitude = payload.latitude
        location.longitude = payload.longitude
    else:
        location = WorkerProfileLocation(user_id=user.id, latitude=payload.latitude, longitude=payload.longitude)
        db.add(location)
    db.commit()
    return {"latitude": float(location.latitude), "longitude": float(location.longitude)}


@router.delete(f"{settings.api_prefix}/profile/worker-location", status_code=204)
def delete_worker_profile_location(db: Session = Depends(get_db), user: User = Depends(require_roles("worker"))):
    location = db.get(WorkerProfileLocation, user.id)
    if location:
        db.delete(location)
        db.commit()


@router.patch(f"{settings.api_prefix}/profile")
def update_profile(payload: ProfileUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    values = payload.model_dump(exclude_unset=True)
    if "email" in values and values["email"]:
        values["email"] = values["email"].lower().strip()
        duplicate = db.scalar(select(User.id).where(func.lower(User.email) == values["email"], User.id != user.id))
        if duplicate:
            raise HTTPException(status_code=409, detail="Email address is already in use")
    if "name" in values:
        if values["name"] is None:
            raise HTTPException(status_code=422, detail="Name is required")
        values["name"] = values["name"].strip()
        if len(values["name"]) < 2:
            raise HTTPException(status_code=422, detail="Name must contain at least two characters")
    for field in ("name", "email"):
        if field in values:
            setattr(user, field, values.pop(field))
    if user.role == "customer" and "location" in values:
        location = (values.pop("location") or "").strip()
        if location:
            home = db.scalar(
                select(SavedAddress)
                .where(SavedAddress.user_id == user.id, SavedAddress.label == "Home")
                .order_by(SavedAddress.created_at.desc())
                .limit(1)
            )
            if home:
                if home.address != location:
                    home.address = location
                    home.latitude = None
                    home.longitude = None
            else:
                db.add(SavedAddress(user_id=user.id, label="Home", address=location))
    if user.role == "worker":
        profile = db.get(WorkerProfile, user.id)
        if profile:
            categories = values.pop("categories", None)
            if categories is not None:
                clean_categories = list(dict.fromkeys(category.strip() for category in categories if category.strip()))
                if not clean_categories:
                    raise HTTPException(status_code=422, detail="Select at least one worker service category")
                profile.category = clean_categories[0]
                db.query(WorkerServiceCategory).filter(WorkerServiceCategory.worker_id == user.id).delete()
                db.add_all(WorkerServiceCategory(worker_id=user.id, category=category) for category in clean_categories)
            for field, value in values.items():
                setattr(profile, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email address is already in use") from exc
    return _user_data(user, db)


@router.patch(f"{settings.api_prefix}/worker/availability")
def update_worker_availability(payload: WorkerAvailabilityUpdate, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    profile = db.get(WorkerProfile, worker.id)
    if not profile:
        raise HTTPException(status_code=409, detail="Complete your worker profile before changing availability")
    if profile.verification_status != "Approved":
        if profile.is_available:
            profile.is_available = False
            db.commit()
        if payload.is_available:
            detail = (
                "Your verification was rejected. Resubmit valid documents for Admin approval before going online."
                if profile.verification_status == "Rejected"
                else "Your documents are under review. You can go online after Admin approval."
            )
            raise HTTPException(status_code=403, detail=detail)
        return {"is_available": False, "verification_status": profile.verification_status}
    was_available = profile.is_available
    profile.is_available = payload.is_available
    if was_available != payload.is_available:
        pending_offers = db.scalars(
            select(BookingOffer).where(
                BookingOffer.worker_id == worker.id,
                BookingOffer.status == "pending",
            )
        ).all()
        booking_ids = [offer.booking_id for offer in pending_offers]
        if not payload.is_available and booking_ids:
            db.query(Notification).filter(
                Notification.user_id == worker.id,
                Notification.booking_id.in_(booking_ids),
                Notification.kind == "job_request",
            ).delete(synchronize_session=False)
        elif payload.is_available and profile.verification_status == "Approved":
            for offer in pending_offers:
                booking = db.get(Booking, offer.booking_id)
                service = db.get(Service, booking.service_id) if booking else None
                if booking and service and booking.status == "pending":
                    _notify(db, worker.id, "Service request available", f"{booking.code} · {service.name} · {booking.address}", "job_request", booking.id)
    db.commit()
    return {"is_available": profile.is_available}


@router.get(f"{settings.api_prefix}/favorites/workers")
def list_favorite_workers(db: Session = Depends(get_db), customer: User = Depends(require_roles("customer"))):
    favs = db.scalars(select(FavoriteWorker).where(FavoriteWorker.customer_id == customer.id)).all()
    if not favs:
        return []
    worker_ids = [f.worker_id for f in favs]
    users = db.scalars(select(User).where(User.id.in_(worker_ids), User.is_active.is_(True))).all()
    return _users_data(users, db)


@router.post(f"{settings.api_prefix}/favorites/workers/{{worker_id}}", status_code=201)
def add_favorite_worker(worker_id: str, db: Session = Depends(get_db), customer: User = Depends(require_roles("customer"))):
    worker = db.get(User, worker_id)
    if not worker or worker.role != "worker" or not worker.is_active:
        raise HTTPException(status_code=404, detail="Worker not found")
    existing = db.scalar(select(FavoriteWorker).where(FavoriteWorker.customer_id == customer.id, FavoriteWorker.worker_id == worker_id))
    if not existing:
        db.add(FavoriteWorker(customer_id=customer.id, worker_id=worker_id))
        db.commit()
    return {"worker_id": worker_id, "favorite": True}


@router.delete(f"{settings.api_prefix}/favorites/workers/{{worker_id}}", status_code=204)
def remove_favorite_worker(worker_id: str, db: Session = Depends(get_db), customer: User = Depends(require_roles("customer"))):
    db.query(FavoriteWorker).filter(FavoriteWorker.customer_id == customer.id, FavoriteWorker.worker_id == worker_id).delete()
    db.commit()


@router.post(f"{settings.api_prefix}/notifications/device-token", status_code=201)
def register_device_token(payload: DeviceTokenCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    existing = db.scalar(select(DeviceToken).where(DeviceToken.token == payload.token.strip()))
    if existing:
        existing.user_id = user.id
        existing.platform = payload.platform
    else:
        db.add(DeviceToken(user_id=user.id, platform=payload.platform, token=payload.token.strip()))
    db.commit()
    return {"registered": True, "platform": payload.platform}


@router.get(f"{settings.api_prefix}/addresses")
def list_addresses(db: Session = Depends(get_db), user: User = Depends(require_roles("customer"))):
    rows = db.scalars(select(SavedAddress).where(SavedAddress.user_id == user.id).order_by(SavedAddress.created_at.desc())).all()
    return [{"id": row.id, "label": row.label, "address": row.address, "latitude": float(row.latitude) if row.latitude is not None else None, "longitude": float(row.longitude) if row.longitude is not None else None} for row in rows]


@router.post(f"{settings.api_prefix}/addresses", status_code=201)
def create_address(payload: AddressCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("customer"))):
    row = SavedAddress(user_id=user.id, **payload.model_dump())
    db.add(row)
    db.commit()
    return {"id": row.id, "label": row.label, "address": row.address, "latitude": row.latitude, "longitude": row.longitude}


@router.patch(f"{settings.api_prefix}/addresses/{{address_id}}")
def update_address(address_id: str, payload: AddressCreate, db: Session = Depends(get_db), user: User = Depends(require_roles("customer"))):
    row = db.get(SavedAddress, address_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Address not found")
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    db.commit()
    return {"id": row.id, "label": row.label, "address": row.address, "latitude": row.latitude, "longitude": row.longitude}


@router.delete(f"{settings.api_prefix}/addresses/{{address_id}}", status_code=204)
def delete_address(address_id: str, db: Session = Depends(get_db), user: User = Depends(require_roles("customer"))):
    row = db.get(SavedAddress, address_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Address not found")
    db.delete(row)
    db.commit()


@router.post(f"{settings.api_prefix}/bookings/{{booking_id}}/review", status_code=201)
def review_booking(booking_id: str, payload: ReviewCreate, db: Session = Depends(get_db), customer: User = Depends(require_roles("customer"))):
    booking = _get_booking(db, booking_id, customer)
    if booking.customer_id != customer.id or booking.status not in {"completed", "closed"} or not booking.worker_id:
        raise HTTPException(status_code=409, detail="You can review a completed booking only")
    if db.scalar(select(Review.id).where(Review.booking_id == booking.id)):
        raise HTTPException(status_code=409, detail="This booking already has a review")
    row = Review(booking_id=booking.id, customer_id=customer.id, worker_id=booking.worker_id, rating=payload.rating, comment=payload.comment)
    db.add(row)
    db.commit()
    return {"id": row.id, "booking_id": booking.code, "rating": row.rating, "comment": row.comment, "created_at": row.created_at}


@router.get(f"{settings.api_prefix}/bookings/{{booking_id}}/review")
def get_booking_review(booking_id: str, db: Session = Depends(get_db), customer: User = Depends(require_roles("customer"))):
    booking = _get_booking(db, booking_id, customer)
    if booking.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    review = db.scalar(select(Review).where(Review.booking_id == booking.id))
    if not review:
        return None
    return {"id": review.id, "booking_id": booking.code, "rating": review.rating, "comment": review.comment, "created_at": review.created_at}
