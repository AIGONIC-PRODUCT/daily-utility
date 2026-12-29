from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import hmac
import math
from pathlib import Path
from secrets import randbelow, token_hex
import bcrypt
import httpx
import jwt
from fastapi import Depends, FastAPI, File, HTTPException, Response, UploadFile, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.dependencies import AUTH_COOKIE_NAME, get_current_user, get_db, require_roles
from app.core.security import create_access_token, hash_password, new_otp, otp_hash, verify_otp_hash, verify_password, decode_access_token
from app.db.session import Base, SessionLocal, engine
from app.models import (
    AdminAuditLog, AgencyBranch, Booking, BookingEvent, BookingItem, BookingLocation,
    BookingMessage, BookingOffer, BookingShareLink, BookingWorkPhoto, ChargeRequest, Complaint,
    DeviceToken, FavoriteWorker, IdempotencyRecord, Invoice, Notification, OtpCode, PaymentOrder, PaymentRefund,
    PaymentWebhookEvent, PlatformSetting, PromotionalCampaign, Review, SavedAddress,
    Service, ServiceCategory, ServiceSubcategory, User, WorkerBankAccount, WorkerDocument,
    WorkerLeave, WorkerPayout, WorkerPortfolioItem, WorkerProfile, WorkerProfileLocation,
    WorkerServiceCategory, now_utc,
)
from app.realtime import booking_sockets
from app.schemas import (
    AddressCreate, AssignmentRequest, BookingCancellationRequest,
    BookingCreate, BookingRescheduleRequest, ChargeCreate, ChargeDecision, EmailCheckRequest,
    LoginPasswordRequest, LocationUpdate, OtpSendRequest, OtpSendResponse, OtpVerifyRequest,
    ProfileUpdate, RegisterRequest, ReviewCreate, StatusRequest, UserStatusUpdate,
    WorkerProfileLocationUpdate, WorkerVerification,
)

ALLOWED_TRANSITIONS = {
    "accepted": {"on_the_way"},
    "on_the_way": {"arrived"},
    "arrived": {"in_progress"},
    "in_progress": {"completed"},
    "completed": {"closed"},
}

ALLOWED_DOCUMENT_TYPES = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
}

ALLOWED_PHOTO_TYPES = {
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".webp": ("image/webp", b"RIFF"),
}


async def _validate_uploaded_file(
    upload: UploadFile,
    allowed_types: dict[str, tuple[str, bytes]],
    type_error_detail: str,
    size_error_detail: str,
) -> tuple[str, str, bytes]:
    suffix = Path(upload.filename or "").suffix.lower()
    expected = allowed_types.get(suffix)
    if not expected or upload.content_type != expected[0]:
        raise HTTPException(status_code=415, detail=type_error_detail)
    content = await upload.read(settings.max_upload_bytes + 1)
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail=size_error_detail)
    if not content.startswith(expected[1]):
        raise HTTPException(status_code=415, detail="The uploaded file content does not match its file type")
    if suffix == ".webp" and (len(content) < 12 or content[8:12] != b"WEBP"):
        raise HTTPException(status_code=415, detail="The uploaded file content does not match its file type")
    return suffix, expected[0], content


def _save_upload_bytes(owner_id: str, suffix: str, content: bytes) -> str:
    filename = f"{owner_id}-{token_hex(12)}{suffix}"
    path = Path(settings.upload_dir).resolve() / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return filename


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_lat1 = math.radians(lat1)
    r_lat2 = math.radians(lat2)
    d_lat = r_lat2 - r_lat1
    d_lon = math.radians(lon2 - lon1)
    a = math.sin(d_lat / 2) ** 2 + math.cos(r_lat1) * math.cos(r_lat2) * math.sin(d_lon / 2) ** 2
    return 6371.0 * 2.0 * math.asin(min(1.0, math.sqrt(a)))


def _new_pin(length: int = 4) -> str:
    return "".join(str(randbelow(10)) for _ in range(length))


def _get_setting_float(db: Session, key: str, default: float) -> float:
    row = db.get(PlatformSetting, key)
    if not row:
        return default
    try:
        return float(row.value)
    except ValueError:
        return default


def _duration_minutes(duration_text: str) -> int:
    match = [int(n) for n in __import__("re").findall(r"\d+", duration_text or "")]
    if not match:
        return 60
    if "hour" in (duration_text or "").lower() or "hr" in (duration_text or "").lower():
        return max(30, match[0] * 60)
    return max(15, match[0])


def _users_data(users: list[User], db: Session) -> list[dict]:
    if not users:
        return []
    worker_ids = [user.id for user in users if user.role == "worker"]
    profiles = {
        profile.user_id: profile
        for profile in db.scalars(select(WorkerProfile).where(WorkerProfile.user_id.in_(worker_ids))).all()
    } if worker_ids else {}
    categories_by_worker: dict[str, list[str]] = {}
    if worker_ids:
        for worker_id, category in db.execute(
            select(WorkerServiceCategory.worker_id, WorkerServiceCategory.category).where(WorkerServiceCategory.worker_id.in_(worker_ids))
        ).all():
            categories_by_worker.setdefault(worker_id, []).append(category)

    result = []
    for user in users:
        data = {
            "id": user.id, "name": user.name, "email": user.email, "mobile": user.mobile,
            "role": user.role, "organization_id": user.organization_id, "is_verified": user.is_verified, "created_at": user.created_at,
            "saved_location": (
                {
                    "latitude": float(user.location_latitude) if user.location_latitude is not None else None,
                    "longitude": float(user.location_longitude) if user.location_longitude is not None else None,
                    "address": user.location_address or "",
                    "updated_at": user.location_updated_at.isoformat() if user.location_updated_at else None,
                }
                if (user.location_latitude is not None or user.location_longitude is not None or user.location_address)
                else None
            ),
        }
        profile = profiles.get(user.id)
        if profile:
            data["worker_profile"] = {
                "category": profile.category, "skills": profile.skills,
                "experience_years": profile.experience_years, "daily_pay": float(profile.daily_pay),
                "availability": profile.availability, "location": profile.location,
                "service_radius_km": profile.service_radius_km,
                "working_hours": profile.working_hours,
                "bio": profile.bio,
                "agency_branch_id": profile.agency_branch_id,
                "categories": categories_by_worker.get(user.id) or [profile.category],
                "is_available": bool(profile.is_available and profile.verification_status == "Approved"),
                "verification_status": profile.verification_status, "rejection_reason": profile.rejection_reason,
                "id_document_type": profile.id_document_type,
                "id_document_number": profile.id_document_number,
                "reviewed_by": profile.reviewed_by,
                "reviewed_at": profile.reviewed_at,
                "profile_photo_url": f"{settings.api_prefix}/workers/{user.id}/avatar" if profile.profile_photo_path else None,
            }
        result.append(data)
    return result


def _user_data(user: User, db: Session) -> dict:
    return _users_data([user], db)[0]


def _token_response(user: User, db: Session, response: Response | None = None) -> dict:
    token = create_access_token(user.id, user.role, organization_id=user.organization_id)
    if response is not None:
        response.set_cookie(
            key=AUTH_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=settings.app_env.lower() in {"production", "staging"},
            max_age=settings.jwt_access_token_expire_minutes * 60,
            path="/",
        )
    return {"access_token": token, "token_type": "bearer", "user": _user_data(user, db)}


CUSTOMER_ALLOWED_BOOKING_NOTIFICATION_TITLES = {
    "Booking Request Received",
    "Booking Accepted",
    "Service Completed",
}


def _notify(db: Session, user_id: str | None, title: str, message: str, kind: str, booking_id: str | None = None) -> None:
    if not user_id:
        return
    recipient = db.get(User, user_id)
    if recipient is not None and recipient.role == "customer" and kind in {"booking", "payment", "invoice"}:
        if title not in CUSTOMER_ALLOWED_BOOKING_NOTIFICATION_TITLES:
            return
        if booking_id:
            dup_in_session = any(
                isinstance(obj, Notification)
                and obj.user_id == user_id
                and obj.booking_id == booking_id
                and obj.title == title
                and (title != "Booking Accepted" or obj.message == message)
                for obj in db.new
            )
            if dup_in_session:
                return
            dup_query = select(Notification.id).where(
                Notification.user_id == user_id,
                Notification.booking_id == booking_id,
                Notification.title == title,
            )
            if title == "Booking Accepted":
                dup_query = dup_query.where(Notification.message == message)
            if db.scalar(dup_query):
                return
    db.add(Notification(user_id=user_id, title=title, message=message, kind=kind, booking_id=booking_id))


def _event(db: Session, booking: Booking, actor: User | None, event_type: str, old: str | None, new: str | None, note: str = "") -> None:
    db.add(BookingEvent(booking_id=booking.id, actor_id=actor.id if actor else None, event_type=event_type, from_status=old, to_status=new, note=note))


def _get_booking(db: Session, booking_id: str, user: User | None = None) -> Booking:
    booking = db.get(Booking, booking_id)
    if not booking:
        booking = db.scalar(select(Booking).where(Booking.code == booking_id))
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if user and user.organization_id and booking.organization_id != user.organization_id:
        raise HTTPException(status_code=404, detail="Booking not found")
    if user and user.role != "agency" and user.id not in {booking.customer_id, booking.worker_id}:
        offer = db.scalar(
            select(BookingOffer.id)
            .join(WorkerProfile, WorkerProfile.user_id == BookingOffer.worker_id)
            .where(
                BookingOffer.booking_id == booking.id,
                BookingOffer.worker_id == user.id,
                BookingOffer.status == "pending",
                WorkerProfile.verification_status == "Approved",
                WorkerProfile.is_available.is_(True),
            )
        ) if user.role == "worker" else None
        if not offer:
            raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def _services_data(services: list[Service], db: Session) -> list[dict]:
    if not services:
        return []
    service_ids = [service.id for service in services]
    review_stats = {
        service_id: (round(float(avg_rating or 0), 1), int(count or 0))
        for service_id, avg_rating, count in db.execute(
            select(Booking.service_id, func.avg(Review.rating), func.count(Review.id))
            .join(Booking, Review.booking_id == Booking.id)
            .where(Booking.service_id.in_(service_ids))
            .group_by(Booking.service_id)
        ).all()
    }
    return [
        {
            "id": service.id, "name": service.name, "category": service.category,
            "subcategory": service.subcategory,
            "worker_category": service.worker_category, "description": service.description,
            "base_price": float(service.base_price), "is_free": service.is_free,
            "is_featured": service.is_featured,
            "offer_label": service.offer_label,
            "discount_percent": service.discount_percent,
            "duration": service.duration,
            "rating": review_stats.get(service.id, (0.0, 0))[0],
            "review_count": review_stats.get(service.id, (0.0, 0))[1],
        }
        for service in services
    ]


def _service_data(service: Service, db: Session) -> dict:
    return _services_data([service], db)[0]


def _bookings_data(db: Session, bookings: list[Booking], include_private: bool = True, viewer: User | None = None) -> list[dict]:
    if not bookings:
        return []
    booking_ids = [booking.id for booking in bookings]
    service_ids = {booking.service_id for booking in bookings}
    user_ids = {booking.customer_id for booking in bookings} | {booking.worker_id for booking in bookings if booking.worker_id}
    worker_ids = {booking.worker_id for booking in bookings if booking.worker_id}

    services = {row.id: row for row in db.scalars(select(Service).where(Service.id.in_(service_ids))).all()}
    users = {row.id: row for row in db.scalars(select(User).where(User.id.in_(user_ids))).all()}
    profiles = {
        row.user_id: row for row in db.scalars(select(WorkerProfile).where(WorkerProfile.user_id.in_(worker_ids))).all()
    } if worker_ids else {}
    events_by_booking: dict[str, list[BookingEvent]] = {}
    for event in db.scalars(select(BookingEvent).where(BookingEvent.booking_id.in_(booking_ids)).order_by(BookingEvent.created_at)).all():
        events_by_booking.setdefault(event.booking_id, []).append(event)
    charges_by_booking: dict[str, list[ChargeRequest]] = {}
    for charge in db.scalars(select(ChargeRequest).where(ChargeRequest.booking_id.in_(booking_ids)).order_by(ChargeRequest.created_at)).all():
        charges_by_booking.setdefault(charge.booking_id, []).append(charge)
    items_by_booking: dict[str, list[BookingItem]] = {}
    for item in db.scalars(select(BookingItem).where(BookingItem.booking_id.in_(booking_ids))).all():
        items_by_booking.setdefault(item.booking_id, []).append(item)
    photos_by_booking: dict[str, list[BookingWorkPhoto]] = {}
    for photo in db.scalars(select(BookingWorkPhoto).where(BookingWorkPhoto.booking_id.in_(booking_ids)).order_by(BookingWorkPhoto.created_at)).all():
        photos_by_booking.setdefault(photo.booking_id, []).append(photo)
    invoices = {row.booking_id: row for row in db.scalars(select(Invoice).where(Invoice.booking_id.in_(booking_ids))).all()}
    locations = {row.booking_id: row for row in db.scalars(select(BookingLocation).where(BookingLocation.booking_id.in_(booking_ids))).all()}
    worker_ratings = {
        wid: (round(float(avg_r), 1), int(cnt))
        for wid, avg_r, cnt in db.execute(
            select(Review.worker_id, func.avg(Review.rating), func.count(Review.id))
            .where(Review.worker_id.in_(worker_ids))
            .group_by(Review.worker_id)
        ).all()
    } if worker_ids else {}
    unread_counts = {
        bid: int(cnt)
        for bid, cnt in db.execute(
            select(BookingMessage.booking_id, func.count(BookingMessage.id))
            .where(
                BookingMessage.booking_id.in_(booking_ids),
                BookingMessage.read_at.is_(None),
                BookingMessage.sender_id != viewer.id,
            )
            .group_by(BookingMessage.booking_id)
        ).all()
    } if viewer is not None else {}
    offered_booking_ids: set[str] = set()
    if viewer is not None and viewer.role == "worker" and booking_ids:
        offered_booking_ids = set(
            db.scalars(
                select(BookingOffer.booking_id)
                .join(WorkerProfile, WorkerProfile.user_id == BookingOffer.worker_id)
                .where(
                    BookingOffer.booking_id.in_(booking_ids),
                    BookingOffer.worker_id == viewer.id,
                    BookingOffer.status == "pending",
                    WorkerProfile.verification_status == "Approved",
                    WorkerProfile.is_available.is_(True),
                )
            ).all()
        )

    results = []
    for booking in bookings:
        service = services.get(booking.service_id)
        customer = users.get(booking.customer_id)
        worker = users.get(booking.worker_id) if booking.worker_id else None
        worker_profile = profiles.get(booking.worker_id) if booking.worker_id else None
        events = events_by_booking.get(booking.id, [])
        charges = charges_by_booking.get(booking.id, [])
        items = items_by_booking.get(booking.id, [])
        photos = photos_by_booking.get(booking.id, [])
        invoice = invoices.get(booking.id)
        addons_amt = sum(float(c.requested_amount) for c in charges if c.status == "approved")
        base_amt = float(booking.base_amount)
        service_amt = round(base_amt + addons_amt, 2)
        fee_val = int(booking.platform_fee_amount) if booking.platform_fee_amount is not None else None
        total_payable = round(service_amt + (fee_val or 0), 2)
        has_final_invoice = invoice is not None and invoice.payment_status in {"paid", "partially_refunded", "refunded"}
        total = float(invoice.total_amount) if has_final_invoice else total_payable
        payment_status = invoice.payment_status if has_final_invoice else (booking.payment_status or "not_initiated")
        payment_method = (invoice.payment_method if has_final_invoice and invoice.payment_method else booking.payment_method)
        payment_confirmed_at = (invoice.paid_at if has_final_invoice and invoice.paid_at else booking.payment_confirmed_at)
        invoice_status = "generated" if has_final_invoice else "not_generated"
        invoice_number = invoice.invoice_number if has_final_invoice else None
        completed_event = next((e for e in reversed(events) if e.to_status == "completed"), None)
        if completed_event is None:
            completed_event = next((e for e in reversed(events) if e.to_status == "closed"), None)
        completed_at = _aware(completed_event.created_at) if completed_event is not None else None
        location = locations.get(booking.id)
        can_view_arrival_otp = (
            (viewer is None or viewer.role == "agency" or viewer.id == booking.customer_id)
            and booking.booking_otp_verified_at is None
        )
        can_view_completion_otp = viewer is not None and viewer.role == "agency"
        show_worker_card = bool(
            worker is not None
            and booking.status not in {"pending", "assigned"}
        )
        can_expose_worker_phone = bool(
            show_worker_card
            and booking.status in {"accepted", "on_the_way", "arrived", "in_progress"}
            and (viewer is None or viewer.role == "agency" or viewer.id in {booking.customer_id, booking.worker_id})
        )
        worker_details = (
            {
                "name": worker.name,
                "category": (worker_profile.category if worker_profile else None) or (service.worker_category if service else ""),
                "verified": bool(worker_profile and worker_profile.verification_status == "Approved" and worker.is_verified),
                "verification_status": worker_profile.verification_status if worker_profile else None,
                "rating": worker_ratings[worker.id][0] if worker.id in worker_ratings and worker_ratings[worker.id][1] > 0 else None,
                "review_count": worker_ratings[worker.id][1] if worker.id in worker_ratings else 0,
                "experience_years": worker_profile.experience_years if worker_profile else 0,
                "phone": worker.mobile if can_expose_worker_phone else None,
                "avatar_url": f"{settings.api_prefix}/workers/{worker.id}/avatar" if (worker_profile and worker_profile.profile_photo_path) else None,
                "vehicle_details": None,
            }
            if show_worker_card
            else None
        )
        is_authorized_worker_for_booking = bool(
            viewer is not None
            and viewer.role == "worker"
            and (
                booking.worker_id == viewer.id
                or (booking.status == "pending" and booking.id in offered_booking_ids)
            )
        )
        can_view_customer_details = bool(
            customer is not None
            and (
                viewer is None
                or viewer.role == "agency"
                or viewer.id == booking.customer_id
                or is_authorized_worker_for_booking
            )
        )
        can_expose_customer_phone = bool(
            can_view_customer_details
            and (
                viewer is None
                or viewer.role == "agency"
                or viewer.id == booking.customer_id
                or (
                    is_authorized_worker_for_booking
                    and booking.status in {"pending", "assigned", "accepted", "on_the_way", "arrived", "in_progress"}
                )
            )
        )
        customer_details = (
            {
                "name": customer.name,
                "address": booking.address,
                "phone": customer.mobile if can_expose_customer_phone else None,
            }
            if can_view_customer_details
            else None
        )
        booking_type = booking.booking_type if booking.booking_type in {"instant", "scheduled"} else "scheduled"
        aware_scheduled_at = _aware(booking.scheduled_at)

        distance_km = None
        eta_minutes = None
        if location and booking.service_latitude is not None and booking.service_longitude is not None:
            distance_km = round(_haversine_km(float(location.latitude), float(location.longitude), float(booking.service_latitude), float(booking.service_longitude)), 2)
            eta_minutes = max(3, int(round((distance_km / 22.0) * 60)))

        data = {
            "id": booking.id, "code": booking.code, "customer_id": booking.customer_id,
            "organization_id": booking.organization_id,
            "customer": customer.name if customer else "", "worker_id": booking.worker_id if (show_worker_card or (viewer is not None and (viewer.role == "agency" or viewer.id == booking.worker_id))) else None,
            "worker": worker.name if show_worker_card else None, "service_id": booking.service_id,
            "worker_verification_status": worker_profile.verification_status if show_worker_card and worker_profile else None,
            "worker_details": worker_details,
            "customer_details": customer_details,
            "unread_message_count": unread_counts.get(booking.id, 0),
            "booking_type": booking_type,
            "priority": booking.priority,
            "estimated_duration_minutes": booking.estimated_duration_minutes,
            "booking_otp": booking.booking_otp if can_view_arrival_otp else None,
            "completion_otp": booking.completion_otp if can_view_completion_otp else None,
            "booking_otp_verified": booking.booking_otp_verified_at is not None,
            "booking_otp_verified_at": booking.booking_otp_verified_at,
            "completion_otp_verified": booking.completion_otp_verified_at is not None,
            "completion_otp_verified_at": booking.completion_otp_verified_at,
            "no_show_reported_by": booking.no_show_reported_by,
            "offer_expires_at": booking.offer_expires_at,
            "parent_booking_id": booking.parent_booking_id,
            "service": service.name if service else "", "category": service.category if service else "",
            "worker_category": service.worker_category if service else "", "date": aware_scheduled_at,
            "scheduled_at": None if booking_type == "instant" else aware_scheduled_at,
            "address": booking.address, "instructions": booking.instructions,
            "service_location": {"latitude": float(booking.service_latitude), "longitude": float(booking.service_longitude)} if booking.service_latitude is not None and booking.service_longitude is not None else None,
            "base_amount": base_amt, "approved_addons_amount": round(addons_amt, 2),
            "service_amount": service_amt,
            "platform_fee_amount": fee_val,
            "platform_fee_saved_at": booking.platform_fee_saved_at,
            "platform_fee_confirmed": booking.platform_fee_confirmed_at is not None,
            "platform_fee_confirmed_at": booking.platform_fee_confirmed_at,
            "total_payable": total_payable,
            "amount": total, "status": booking.status,
            "payment_status": payment_status,
            "payment_method": payment_method,
            "payment_confirmed_at": payment_confirmed_at,
            "invoice_status": invoice_status,
            "invoice_number": invoice_number,
            "completed_at": completed_at,
            "created_at": booking.created_at,
            "items": [{"id": i.id, "service_id": i.service_id, "service_name": i.service_name, "quantity": i.quantity, "unit_price": float(i.unit_price), "duration": i.duration} for i in items],
            "work_photos": [{"id": p.id, "phase": p.phase, "caption": p.caption, "materials_used": p.materials_used, "url": f"{settings.api_prefix}/work-photos/{p.id}", "created_at": p.created_at} for p in photos],
            "events": [{"event_type": e.event_type, "from_status": e.from_status, "to_status": e.to_status, "note": e.note, "created_at": e.created_at} for e in events],
            "charges": [{"id": c.id, "description": c.description, "items": c.items, "labour_amount": float(c.labour_amount), "requested_amount": float(c.requested_amount), "status": c.status, "decision_note": c.decision_note, "created_at": c.created_at, "decided_at": c.decided_at} for c in charges],
            "location": {"latitude": float(location.latitude), "longitude": float(location.longitude), "accuracy_m": float(location.accuracy_m) if location.accuracy_m is not None else None, "distance_km": distance_km, "eta_minutes": eta_minutes, "updated_at": location.updated_at} if location else None,
        }
        if not include_private:
            data.pop("customer_id", None)
            data.pop("worker_id", None)
            data.pop("organization_id", None)
        results.append(data)
    return results


def _booking_data(db: Session, booking: Booking, include_private: bool = True, viewer: User | None = None) -> dict:
    return _bookings_data(db, [booking], include_private, viewer=viewer)[0]


def _score_matching_workers(
    db: Session,
    service: Service,
    latitude: float | None = None,
    longitude: float | None = None,
    scheduled_at: datetime | None = None,
    exclude_worker_id: str | None = None,
    preferred_worker_id: str | None = None,
) -> list[tuple[float, User, WorkerProfile, float | None, float | None]]:
    filters = [
        User.is_active.is_(True),
        WorkerProfile.verification_status == "Approved",
        WorkerProfile.is_available.is_(True),
        or_(
            func.lower(WorkerProfile.category) == service.worker_category.lower(),
            WorkerProfile.user_id.in_(
                select(WorkerServiceCategory.worker_id).where(
                    func.lower(WorkerServiceCategory.category) == service.worker_category.lower()
                )
            ),
        ),
    ]
    if exclude_worker_id:
        filters.append(User.id != exclude_worker_id)
    workers = db.scalars(select(User).join(WorkerProfile, WorkerProfile.user_id == User.id).where(*filters)).all()
    if not workers:
        return []

    worker_ids = [w.id for w in workers]
    profiles = {p.user_id: p for p in db.scalars(select(WorkerProfile).where(WorkerProfile.user_id.in_(worker_ids))).all()}
    pins = {p.user_id: p for p in db.scalars(select(WorkerProfileLocation).where(WorkerProfileLocation.user_id.in_(worker_ids))).all()}
    rating_map = {
        wid: float(avg_r or 4.5)
        for wid, avg_r in db.execute(select(Review.worker_id, func.avg(Review.rating)).where(Review.worker_id.in_(worker_ids)).group_by(Review.worker_id)).all()
    }
    workload_map = {
        wid: int(cnt or 0)
        for wid, cnt in db.execute(
            select(Booking.worker_id, func.count(Booking.id))
            .where(Booking.worker_id.in_(worker_ids), Booking.status.in_(["assigned", "accepted", "on_the_way", "arrived", "in_progress"]))
            .group_by(Booking.worker_id)
        ).all()
    }
    leaves = db.scalars(
        select(WorkerLeave).where(WorkerLeave.worker_id.in_(worker_ids), WorkerLeave.status == "approved")
    ).all()
    check_time = _aware(scheduled_at) if scheduled_at else now_utc()
    on_leave_ids = {
        lv.worker_id
        for lv in leaves
        if _aware(lv.start_date) <= check_time <= _aware(lv.end_date)
    }

    scored: list[tuple[float, User, WorkerProfile, float | None, float | None]] = []
    for worker in workers:
        if worker.id in on_leave_ids:
            continue
        profile = profiles[worker.id]
        pin = pins.get(worker.id)
        distance_km = None
        if latitude is not None and longitude is not None and pin:
            distance_km = _haversine_km(latitude, longitude, float(pin.latitude), float(pin.longitude))
            if distance_km > max(5, profile.service_radius_km):
                continue
        avg_rating = rating_map.get(worker.id, 4.5)
        active_jobs = workload_map.get(worker.id, 0)
        score = avg_rating * 20.0 + min(profile.experience_years, 15) * 1.5 - active_jobs * 8.0
        if distance_km is not None:
            score += max(0.0, 25.0 - distance_km)
        if preferred_worker_id and worker.id == preferred_worker_id:
            score += 40.0
        scored.append((score, worker, profile, distance_km, avg_rating))

    scored.sort(key=lambda item: -item[0])
    return scored


def _offer_booking_to_workers(
    db: Session,
    booking: Booking,
    service: Service,
    *,
    title: str,
    exclude_worker_id: str | None = None,
    preferred_worker_id: str | None = None,
) -> int:
    ranked = _score_matching_workers(
        db,
        service,
        latitude=float(booking.service_latitude) if booking.service_latitude is not None else None,
        longitude=float(booking.service_longitude) if booking.service_longitude is not None else None,
        scheduled_at=booking.scheduled_at,
        exclude_worker_id=exclude_worker_id,
        preferred_worker_id=preferred_worker_id,
    )
    if not ranked:
        return 0
    booking.offer_expires_at = now_utc() + timedelta(minutes=20)
    existing_offers = {
        offer.worker_id: offer
        for offer in db.scalars(select(BookingOffer).where(BookingOffer.booking_id == booking.id)).all()
    }
    for _score, worker, _profile, distance_km, _rating in ranked:
        offer = existing_offers.get(worker.id)
        if offer:
            offer.status = "pending"
        else:
            db.add(BookingOffer(booking_id=booking.id, worker_id=worker.id, status="pending"))
        dist_note = f" · ~{distance_km:.1f} km" if distance_km is not None else ""
        _notify(db, worker.id, title, f"{booking.code} · {service.name} · {booking.address}{dist_note}", "job_request", booking.id)
    return len(ranked)


def _ensure_no_pending_charges(db: Session, booking_id: str) -> list[ChargeRequest]:
    charges = db.scalars(select(ChargeRequest).where(ChargeRequest.booking_id == booking_id)).all()
    if any(charge.status == "pending" for charge in charges):
        raise HTTPException(status_code=409, detail="Resolve all pending additional-charge requests before completing the job")
    return [charge for charge in charges if charge.status == "approved"]


def _booking_billing_totals(db: Session, booking: Booking) -> tuple[Decimal, list[dict], Decimal, int | None, Decimal]:
    approved_charges = db.scalars(
        select(ChargeRequest).where(ChargeRequest.booking_id == booking.id, ChargeRequest.status == "approved")
    ).all()
    approved = [
        {
            "id": charge.id,
            "description": charge.description,
            "items": charge.items,
            "labour_amount": float(charge.labour_amount),
            "amount": float(charge.requested_amount),
        }
        for charge in approved_charges
    ]
    base = Decimal(str(booking.base_amount))
    addons = sum((Decimal(str(item["amount"])) for item in approved), Decimal("0"))
    fee_val = int(booking.platform_fee_amount) if booking.platform_fee_amount is not None else None
    total_payable = base + addons + Decimal(fee_val or 0)
    return base, approved, addons, fee_val, total_payable


def _issue_invoice(
    db: Session,
    booking: Booking,
    *,
    payment_method: str | None = None,
    paid_at: datetime | None = None,
    confirmed_by: str | None = None,
) -> Invoice:
    existing = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id).with_for_update())
    base, approved, _addons, fee_val, total_payable = _booking_billing_totals(db, booking)
    resolved_method = payment_method or booking.payment_method
    resolved_paid_at = paid_at or booking.payment_confirmed_at or now_utc()
    resolved_confirmer = confirmed_by if confirmed_by is not None else booking.payment_confirmed_by
    if existing:
        existing.base_amount = float(base)
        existing.approved_addons = approved
        existing.platform_fee_amount = int(fee_val or 0)
        existing.platform_fee_set_at = booking.platform_fee_saved_at or existing.platform_fee_set_at
        existing.platform_fee_set_by = booking.platform_fee_saved_by or existing.platform_fee_set_by
        existing.total_amount = float(total_payable)
        if existing.payment_status not in {"partially_refunded", "refunded"}:
            existing.payment_status = "paid"
        if resolved_method:
            existing.payment_method = resolved_method
        if not existing.paid_at:
            existing.paid_at = resolved_paid_at
        if existing.confirmed_by is None and resolved_confirmer is not None:
            existing.confirmed_by = resolved_confirmer
        db.flush()
        return existing

    invoice = Invoice(
        invoice_number=f"INV-{booking.code.replace('WC-', '')}",
        booking_id=booking.id,
        base_amount=float(base),
        approved_addons=approved,
        platform_fee_amount=int(fee_val or 0),
        platform_fee_set_at=booking.platform_fee_saved_at,
        platform_fee_set_by=booking.platform_fee_saved_by,
        total_amount=float(total_payable),
        payment_status="paid",
        payment_method=resolved_method,
        paid_at=resolved_paid_at,
        confirmed_by=resolved_confirmer,
    )
    db.add(invoice)
    db.flush()
    return invoice


def _send_otp_sms(mobile: str, code: str) -> None:
    if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from):
        if settings.otp_dev_mode and settings.app_env.lower() != "production":
            print(f"[Daily Utility DEV OTP] {mobile}: {code}", flush=True)
            return
        raise HTTPException(status_code=503, detail="OTP delivery is not configured")
    try:
        response = httpx.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json",
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
            data={"To": mobile, "From": settings.twilio_from, "Body": f"Your Daily Utility verification code is {code}. It expires in 5 minutes."},
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Could not deliver verification code") from exc


def _seed(db: Session) -> None:
    if not db.scalar(select(User).where(User.role == "agency").limit(1)):
        db.add(User(
            name="Daily Utility Admin", email=settings.admin_email.lower(), mobile=settings.admin_mobile,
            role="agency", password_hash=hash_password(settings.admin_password), is_verified=True, is_active=True,
        ))

    seed_categories = [
        ("Plumbing", "plumbing", "Leaks, pipe repairs, taps, bathroom fittings and drainage.", "plumber.webp", 1),
        ("Electrical", "electrical", "Wiring, switches, MCBs, ceiling fans and lighting.", "professional.webp", 2),
        ("Home cleaning", "home-cleaning", "Deep kitchen, bathroom, sofa and full-home cleaning.", "home-cleaning.webp", 3),
        ("AC & Appliances", "ac-appliances", "AC servicing, gas refill, refrigerator and washing machine repair.", "service-team.webp", 4),
        ("Carpentry", "carpentry", "Door hinges, locks, furniture assembly and woodwork.", "onboarding.webp", 5),
        ("Painting", "painting", "Interior wall touch-ups, waterproofing and room painting.", "home-hero.webp", 6),
    ]
    if not db.scalar(select(ServiceCategory.id).limit(1)):
        for name, slug, desc, img, order in seed_categories:
            cat = ServiceCategory(name=name, slug=slug, description=desc, image_key=img, sort_order=order, active=True)
            db.add(cat)
            db.flush()
            sub_map = {
                "Plumbing": [("Pipe Leakage", "pipe-leakage"), ("Tap & Faucet", "tap-faucet"), ("Drainage", "drainage")],
                "Electrical": [("Wiring & Switches", "wiring-switches"), ("Fan & Lighting", "fan-lighting"), ("Inverter & MCB", "inverter-mcb")],
                "Home cleaning": [("Deep Cleaning", "deep-cleaning"), ("Kitchen & Bath", "kitchen-bath"), ("Sofa & Carpet", "sofa-carpet")],
                "AC & Appliances": [("AC Service & Repair", "ac-service"), ("Washing Machine", "washing-machine"), ("Refrigerator", "refrigerator")],
                "Carpentry": [("Door & Locks", "door-locks"), ("Furniture Assembly", "furniture-assembly")],
                "Painting": [("Room Painting", "room-painting"), ("Waterproofing", "waterproofing")],
            }
            for sname, sslug in sub_map.get(name, []):
                db.add(ServiceSubcategory(category_id=cat.id, name=sname, slug=sslug, description=f"{sname} specialists", active=True))

    seed_services = [
        ("AC repair & servicing", "AC & Appliances", "AC Service & Repair", "AC technician", "Diagnostics, jet-pump cleaning and repair for split and window AC systems.", 499, "1-2 hours", True, "15% OFF", 15),
        ("Pipe leakage & tap fix", "Plumbing", "Pipe Leakage", "Plumbing", "Leaks, taps, drains, pipes and bathroom fixture installations.", 299, "1 hour", True, "FAST DISPATCH", 0),
        ("Deep home cleaning", "Home cleaning", "Deep Cleaning", "Home cleaning", "Detailed cleaning for kitchens, bathrooms, bedrooms and living areas.", 599, "2-3 hours", True, "POPULAR", 10),
        ("Electrical repair & switches", "Electrical", "Wiring & Switches", "Electrician", "Safe help with wiring, switches, ceiling fans and MCB lighting.", 349, "1 hour", False, None, 0),
        ("Kitchen & bathroom sanitize", "Home cleaning", "Kitchen & Bath", "Home cleaning", "Grease removal, tile scrubbing and full bathroom sanitization.", 449, "1-2 hours", False, None, 0),
        ("Washing machine repair", "AC & Appliances", "Washing Machine", "AC technician", "Drum, motor, inlet valve and drainage diagnostics for front/top load washers.", 399, "1 hour", False, None, 0),
    ]
    if not db.scalar(select(Service.id).limit(1)):
        for name, category, subcategory, worker_category, description, price, duration, featured, offer, discount in seed_services:
            db.add(Service(
                name=name, category=category, subcategory=subcategory,
                worker_category=worker_category, description=description,
                base_price=price, duration=duration, is_featured=featured,
                offer_label=offer, discount_percent=discount, active=True,
            ))

    if not db.scalar(select(PromotionalCampaign.id).limit(1)):
        db.add_all([
            PromotionalCampaign(title="Summer AC Checkup Offer", subtitle="Verified AC technicians at your doorstep in 45 mins.", badge="15% OFF", discount_text="Save ₹100 on AC Service", target_category="AC & Appliances", active=True),
            PromotionalCampaign(title="Instant Plumbing Dispatch", subtitle="Zero inspection surprises — upfront rates before work starts.", badge="PRIORITY", discount_text="Same-day leak fix", target_category="Plumbing", active=True),
            PromotionalCampaign(title="Sparkling Home Deep Clean", subtitle="Eco-safe kitchen, bath and living space sanitization.", badge="10% OFF", discount_text="Combo savings available", target_category="Home cleaning", active=True),
        ])

    if not db.get(PlatformSetting, "commission_percent"):
        db.add(PlatformSetting(key="commission_percent", value="10"))
    if not db.get(PlatformSetting, "gst_percent"):
        db.add(PlatformSetting(key="gst_percent", value="0"))

    if not db.scalar(select(AgencyBranch.id).limit(1)):
        db.add(AgencyBranch(name="Coimbatore Central Hub", city="Coimbatore", address="RS Puram, Coimbatore, Tamil Nadu", phone="+91 422 254 0100", manager_name="Agency Operations", active=True))

    if settings.test_logins_enabled:
        demo_accounts = [
            ("customer", settings.test_customer_name, settings.test_customer_email, settings.test_customer_mobile),
            ("worker", settings.test_worker_name, settings.test_worker_email, settings.test_worker_mobile),
        ]
        for role, name, email, mobile in demo_accounts:
            email = email.strip().lower()
            mobile = mobile.replace(" ", "").replace("-", "")
            user = db.scalar(select(User).where(or_(func.lower(User.email) == email, User.mobile == mobile)))
            if user:
                continue
            user = User(name=name, email=email, mobile=mobile, role=role, password_hash=None, is_verified=True, is_active=True)
            db.add(user)
            db.flush()
            if role == "worker":
                db.add(WorkerProfile(user_id=user.id, category="Plumbing", skills="Leak repairs, taps, drains and fixture installation", experience_years=5, daily_pay=1200, availability="Available today", location="Chennai", service_radius_km=20, working_hours="08:00-20:00", bio="Verified plumbing specialist with 5+ years of residential experience.", verification_status="Approved"))
    db.commit()


def _check_otp(db: Session, mobile: str, purpose: str, code: str, require_verified: bool = False) -> OtpCode:
    from app.core.phone import normalize_mobile_number

    try:
        mobile = normalize_mobile_number(mobile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile, OtpCode.purpose == purpose, OtpCode.consumed.is_(False)).order_by(OtpCode.created_at.desc()).limit(1))
    if not row:
        raise HTTPException(status_code=400, detail="Request a verification code first")
    if row.attempts >= settings.otp_max_attempts:
        raise HTTPException(status_code=429, detail="Verification attempt limit reached")
    if _aware(row.expires_at) < now_utc():
        row.consumed = True
        db.commit()
        raise HTTPException(status_code=400, detail="Verification code has expired")
    if require_verified and not row.verified:
        raise HTTPException(status_code=400, detail="Verify your mobile number before registering")
    expected_test_otp = settings.active_test_otp
    is_test_otp_match = (
        expected_test_otp is not None
        and settings.is_test_otp_mobile(mobile)
        and hmac.compare_digest(code.strip(), expected_test_otp)
    )
    if not is_test_otp_match and not verify_otp_hash(mobile, purpose, code, row.code_hash):
        row.attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Incorrect verification code")
    return row


def _notify_agency(db: Session, title: str, message: str, kind: str, booking_id: str | None = None) -> None:
    admin_ids = db.scalars(select(User.id).where(User.role == "agency", User.is_active.is_(True))).all()
    for admin_id in admin_ids:
        _notify(db, admin_id, title, message, kind, booking_id)
