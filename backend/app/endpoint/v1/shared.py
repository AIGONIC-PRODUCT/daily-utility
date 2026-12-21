from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from secrets import token_hex
import bcrypt
import httpx
import jwt
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.ai import search_services, support_reply
from app.core.config import settings
from app.core.dependencies import get_current_user, get_db, get_optional_user, require_roles
from app.core.security import create_access_token, create_backend_to_bow_service_token, create_mcp_token, hash_password, new_otp, otp_hash, verify_otp_hash, verify_password, decode_access_token
from app.db.session import Base, SessionLocal, engine
from app.models import (
    AdminAuditLog, AgentPendingAction, AgentUserMemory, Booking, BookingEvent, BookingLocation, BookingOffer, ChargeRequest,
    IdempotencyRecord, Invoice, Notification, OtpCode, PaymentOrder, PaymentRefund, PaymentWebhookEvent,
    Review, SavedAddress, Service, User, WorkerDocument, WorkerProfile,
    WorkerProfileLocation, WorkerServiceCategory, now_utc,
)
from app.realtime import booking_sockets
from app.schemas import (
    AIChatRequest, AISearchRequest, AddressCreate, AssignmentRequest, BookingCancellationRequest,
    BookingCreate, BookingRescheduleRequest, ChargeCreate, ChargeDecision, LoginPasswordRequest,
    LocationUpdate, OtpSendRequest, OtpSendResponse, OtpVerifyRequest, ProfileUpdate,
    RegisterRequest, ReviewCreate, StatusRequest, UserStatusUpdate, WorkerProfileLocationUpdate,
    WorkerVerification,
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

def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value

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
        }
        profile = profiles.get(user.id)
        if profile:
            data["worker_profile"] = {
                "category": profile.category, "skills": profile.skills,
                "experience_years": profile.experience_years, "daily_pay": float(profile.daily_pay),
                "availability": profile.availability, "location": profile.location,
                "categories": categories_by_worker.get(user.id) or [profile.category],
                "is_available": profile.is_available,
                "verification_status": profile.verification_status, "rejection_reason": profile.rejection_reason,
            }
        result.append(data)
    return result


def _user_data(user: User, db: Session) -> dict:
    return _users_data([user], db)[0]

def _token_response(user: User, db: Session) -> dict:
    return {"access_token": create_access_token(user.id, user.role, organization_id=user.organization_id), "token_type": "bearer", "user": _user_data(user, db)}

def _notify(db: Session, user_id: str | None, title: str, message: str, kind: str, booking_id: str | None = None) -> None:
    if user_id:
        db.add(Notification(user_id=user_id, title=title, message=message, kind=kind, booking_id=booking_id))

def _event(db: Session, booking: Booking, actor: User | None, event_type: str, old: str | None, new: str | None, note: str = "") -> None:
    db.add(BookingEvent(booking_id=booking.id, actor_id=actor.id if actor else None, event_type=event_type, from_status=old, to_status=new, note=note))

def _get_booking(db: Session, booking_id: str, user: User | None = None) -> Booking:
    booking = db.get(Booking, booking_id)
    if not booking:
        booking = db.scalar(select(Booking).where(Booking.code == booking_id))
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if user:
        if user.organization_id and booking.organization_id != user.organization_id:
            raise HTTPException(status_code=404, detail="Booking not found")
        if user.role != "agency" and user.id not in {booking.customer_id, booking.worker_id}:
            offer = db.scalar(
                select(BookingOffer.id)
                .join(WorkerProfile, WorkerProfile.user_id == BookingOffer.worker_id)
                .where(
                    BookingOffer.booking_id == booking.id,
                    BookingOffer.worker_id == user.id,
                    BookingOffer.status == "pending",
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
            "worker_category": service.worker_category, "description": service.description,
            "base_price": float(service.base_price), "is_free": service.is_free, "duration": service.duration,
            "rating": review_stats.get(service.id, (0.0, 0))[0],
            "review_count": review_stats.get(service.id, (0.0, 0))[1],
        }
        for service in services
    ]


def _service_data(service: Service, db: Session) -> dict:
    return _services_data([service], db)[0]


def _bookings_data(db: Session, bookings: list[Booking], include_private: bool = True) -> list[dict]:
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
    invoices = {row.booking_id: row for row in db.scalars(select(Invoice).where(Invoice.booking_id.in_(booking_ids))).all()}
    locations = {row.booking_id: row for row in db.scalars(select(BookingLocation).where(BookingLocation.booking_id.in_(booking_ids))).all()}

    results = []
    for booking in bookings:
        service = services.get(booking.service_id)
        customer = users.get(booking.customer_id)
        worker = users.get(booking.worker_id) if booking.worker_id else None
        worker_profile = profiles.get(booking.worker_id) if booking.worker_id else None
        events = events_by_booking.get(booking.id, [])
        charges = charges_by_booking.get(booking.id, [])
        invoice = invoices.get(booking.id)
        location = locations.get(booking.id)
        total = float(booking.base_amount) + sum(float(c.requested_amount) for c in charges if c.status == "approved")
        data = {
            "id": booking.id, "code": booking.code, "customer_id": booking.customer_id,
            "organization_id": booking.organization_id,
            "customer": customer.name if customer else "", "worker_id": booking.worker_id,
            "worker": worker.name if worker else None, "service_id": booking.service_id,
            "worker_verification_status": worker_profile.verification_status if worker_profile else None,
            "booking_type": booking.booking_type,
            "service": service.name if service else "", "category": service.category if service else "",
            "worker_category": service.worker_category if service else "", "date": booking.scheduled_at,
            "address": booking.address, "instructions": booking.instructions,
            "service_location": {"latitude": float(booking.service_latitude), "longitude": float(booking.service_longitude)} if booking.service_latitude is not None and booking.service_longitude is not None else None,
            "base_amount": float(booking.base_amount), "amount": total, "status": booking.status,
            "payment_status": invoice.payment_status if invoice else "unavailable",
            "created_at": booking.created_at,
            "events": [{"event_type": e.event_type, "from_status": e.from_status, "to_status": e.to_status, "note": e.note, "created_at": e.created_at} for e in events],
            "charges": [{"id": c.id, "description": c.description, "items": c.items, "labour_amount": float(c.labour_amount), "requested_amount": float(c.requested_amount), "status": c.status, "decision_note": c.decision_note, "created_at": c.created_at, "decided_at": c.decided_at} for c in charges],
            "location": {"latitude": float(location.latitude), "longitude": float(location.longitude), "accuracy_m": float(location.accuracy_m) if location.accuracy_m is not None else None, "updated_at": location.updated_at} if location else None,
        }
        if not include_private:
            data.pop("customer_id", None)
            data.pop("worker_id", None)
        results.append(data)
    return results


def _booking_data(db: Session, booking: Booking, include_private: bool = True) -> dict:
    return _bookings_data(db, [booking], include_private)[0]


def _offer_booking_to_workers(
    db: Session,
    booking: Booking,
    service: Service,
    *,
    title: str,
    exclude_worker_id: str | None = None,
) -> int:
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
        return 0
    existing_offers = {
        offer.worker_id: offer
        for offer in db.scalars(select(BookingOffer).where(BookingOffer.booking_id == booking.id)).all()
    }
    for worker in workers:
        offer = existing_offers.get(worker.id)
        if offer:
            offer.status = "pending"
        else:
            db.add(BookingOffer(booking_id=booking.id, worker_id=worker.id, status="pending"))
        _notify(db, worker.id, title, f"{booking.code} · {service.name} · {booking.address}", "job_request", booking.id)
    return len(workers)

def _issue_invoice(db: Session, booking: Booking) -> Invoice:
    existing = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
    if existing:
        return existing
    charges = db.scalars(select(ChargeRequest).where(ChargeRequest.booking_id == booking.id)).all()
    if any(charge.status == "pending" for charge in charges):
        raise HTTPException(status_code=409, detail="Resolve all pending additional-charge requests before completing the job")
    approved = [{"id": charge.id, "description": charge.description, "items": charge.items, "labour_amount": float(charge.labour_amount), "amount": float(charge.requested_amount)} for charge in charges if charge.status == "approved"]
    total = float(booking.base_amount) + sum(item["amount"] for item in approved)
    service = db.get(Service, booking.service_id)
    invoice = Invoice(
        invoice_number=f"INV-{booking.code.replace('WC-', '')}", booking_id=booking.id,
        base_amount=float(booking.base_amount), approved_addons=approved,
        total_amount=total, payment_status="free" if total == 0 or service and service.is_free else "unpaid",
    )
    db.add(invoice)
    db.flush()
    return invoice

def _send_otp_sms(mobile: str, code: str) -> None:
    if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from):
        if settings.otp_dev_mode:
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
    seed_services = [
        ("AC repair & servicing", "Repairs", "AC technician", "Diagnostics, seasonal servicing and repair for split and window AC systems.", 499, "1–2 hours"),
        ("Plumbing", "Repairs", "Plumbing", "Leaks, taps, drains, pipes and fixture installations.", 299, "1 hour"),
        ("Deep home cleaning", "Home care", "Home cleaning", "Detailed cleaning for kitchens, bathrooms, bedrooms and living areas.", 599, "2–3 hours"),
        ("Electrical repair", "Repairs", "Electrician", "Safe help with wiring, switches, fans and lighting.", 349, "1 hour"),
        ("Home services", "Home care", "Home cleaning", "Trusted help with everyday home maintenance and care.", 399, "1–2 hours"),
        ("Elder care visit", "Care & tutors", "Elder care", "Scheduled companionship and everyday assistance for older adults.", 799, "2 hours"),
    ]
    if not db.scalar(select(Service.id).limit(1)):
        for name, category, worker_category, description, price, duration in seed_services:
            db.add(Service(name=name, category=category, worker_category=worker_category, description=description, base_price=price, duration=duration, active=True))
    if settings.test_logins_enabled:
        demo_accounts = [
            ("customer", settings.test_customer_name, settings.test_customer_email, settings.test_customer_mobile, settings.test_customer_password),
            ("worker", settings.test_worker_name, settings.test_worker_email, settings.test_worker_mobile, settings.test_worker_password),
        ]
        for role, name, email, mobile, password in demo_accounts:
            email = email.strip().lower()
            mobile = mobile.replace(" ", "").replace("-", "")
            user = db.scalar(select(User).where(or_(func.lower(User.email) == email, User.mobile == mobile)))
            if user:
                continue
            user = User(name=name, email=email, mobile=mobile, role=role, password_hash=hash_password(password), is_verified=True, is_active=True)
            db.add(user)
            db.flush()
            if role == "worker":
                db.add(WorkerProfile(user_id=user.id, category="Plumbing", skills="Leak repairs, taps, drains and fixture installation", experience_years=5, daily_pay=1200, availability="Available today", location="Chennai", verification_status="Approved"))
    db.commit()

def _check_otp(db: Session, mobile: str, purpose: str, code: str, require_verified: bool = False) -> OtpCode:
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
    if not verify_otp_hash(mobile, purpose, code, row.code_hash):
        row.attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Incorrect verification code")
    return row

def _notify_agency(db: Session, title: str, message: str, kind: str, booking_id: str | None = None) -> None:
    admin_ids = db.scalars(select(User.id).where(User.role == "agency", User.is_active.is_(True))).all()
    for admin_id in admin_ids:
        _notify(db, admin_id, title, message, kind, booking_id)
