import json
from pathlib import Path
from fastapi import APIRouter, File, Form, Response, UploadFile
from sqlalchemy.exc import IntegrityError
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import (
    AUTH_COOKIE_NAME,
    _aware,
    _booking_data,
    _check_otp,
    _event,
    _get_booking,
    _issue_invoice,
    _notify,
    _notify_agency,
    _save_upload_bytes,
    _seed,
    _send_otp_sms,
    _service_data,
    _token_response,
    _user_data,
    _validate_uploaded_file,
)
from app.core.phone import normalize_mobile_number
from app.core.security import create_mcp_token
from app.schemas import _normalize_email

router = APIRouter()

DUPLICATE_MOBILE_MESSAGE = "This mobile number is already registered. Please sign in using OTP."
DUPLICATE_EMAIL_MESSAGE = "This email address is already registered to another account."

@router.get(f"{settings.api_prefix}/auth/config")
def auth_config():
    return {"test_logins_enabled": settings.test_logins_enabled}


@router.post(f"{settings.api_prefix}/auth/otp/send", response_model=OtpSendResponse)
def send_otp(payload: OtpSendRequest, db: Session = Depends(get_db)):
    try:
        mobile = normalize_mobile_number(payload.mobile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if payload.purpose == "register" and db.scalar(select(User.id).where(User.mobile == mobile)):
        raise HTTPException(status_code=409, detail=DUPLICATE_MOBILE_MESSAGE)
    if payload.purpose == "login" and not db.scalar(select(User.id).where(User.mobile == mobile, User.is_active.is_(True))):
        raise HTTPException(status_code=404, detail="No active account was found for this mobile number")
    if payload.purpose == "login" and db.scalar(select(User.id).where(User.mobile == mobile, User.role == "agency")):
        raise HTTPException(status_code=403, detail="Agency accounts must sign in with private credentials")
    latest = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile, OtpCode.purpose == payload.purpose).order_by(OtpCode.created_at.desc()).limit(1))
    if latest and not latest.consumed and (now_utc() - _aware(latest.created_at)).total_seconds() < settings.otp_resend_cooldown_seconds:
        raise HTTPException(status_code=429, detail="Please wait before requesting another code")
    window_start = now_utc() - timedelta(minutes=15)
    recent_requests = db.scalar(
        select(func.count(OtpCode.id)).where(
            OtpCode.mobile == mobile,
            OtpCode.purpose == payload.purpose,
            OtpCode.created_at >= window_start,
        )
    ) or 0
    if recent_requests >= 5:
        raise HTTPException(status_code=429, detail="Too many verification code requests. Please try again later.")
    previous_codes = db.scalars(
        select(OtpCode).where(OtpCode.mobile == mobile, OtpCode.purpose == payload.purpose, OtpCode.consumed.is_(False))
    ).all()
    for prev in previous_codes:
        prev.consumed = True
    code = new_otp()
    row = OtpCode(mobile=mobile, purpose=payload.purpose, code_hash=otp_hash(mobile, payload.purpose, code), expires_at=now_utc() + timedelta(minutes=settings.otp_expire_minutes))
    db.add(row)
    db.flush()
    if not settings.is_test_otp_mobile(mobile):
        try:
            _send_otp_sms(mobile, code)
        except HTTPException:
            db.rollback()
            raise
    db.commit()
    return {"message": "Verification code sent", "expires_in_seconds": settings.otp_expire_minutes * 60}


@router.post(f"{settings.api_prefix}/auth/otp/verify")
def verify_otp(payload: OtpVerifyRequest, db: Session = Depends(get_db), response: Response = None):  # type: ignore[assignment]
    try:
        mobile = normalize_mobile_number(payload.mobile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row = _check_otp(db, mobile, payload.purpose, payload.otp)
    if payload.purpose == "register":
        row.verified = True
        completion_deadline = now_utc() + timedelta(minutes=15)
        if _aware(row.expires_at) < completion_deadline:
            row.expires_at = completion_deadline
        db.commit()
        return {"verified": True, "message": "Mobile number verified. Complete registration to continue."}
    user = db.scalar(select(User).where(User.mobile == mobile, User.is_active.is_(True)))
    if not user:
        raise HTTPException(status_code=404, detail="No active account was found")
    if user.role == "agency":
        raise HTTPException(status_code=403, detail="Agency accounts must sign in with private credentials")
    row.verified = True
    row.consumed = True
    user.is_verified = True
    db.commit()
    return _token_response(user, db, response)


@router.post(f"{settings.api_prefix}/auth/login/otp")
def login_otp(payload: OtpVerifyRequest, response: Response, db: Session = Depends(get_db)):
    if payload.purpose != "login":
        raise HTTPException(status_code=422, detail="Login requires an OTP sent for login")
    try:
        mobile = normalize_mobile_number(payload.mobile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row = _check_otp(db, mobile, "login", payload.otp)
    user = db.scalar(select(User).where(User.mobile == mobile, User.is_active.is_(True)))
    if not user:
        raise HTTPException(status_code=404, detail="No active account was found")
    if user.role == "agency":
        raise HTTPException(status_code=403, detail="Agency accounts must sign in with private credentials")
    row.verified = True
    row.consumed = True
    user.is_verified = True
    db.commit()
    return _token_response(user, db, response)


@router.post(f"{settings.api_prefix}/auth/check-email")
def check_email_availability(payload: EmailCheckRequest, db: Session = Depends(get_db)):
    exists = db.scalar(select(User.id).where(func.lower(User.email) == payload.email))
    return {
        "available": exists is None,
        "email": payload.email,
        "message": None if exists is None else DUPLICATE_EMAIL_MESSAGE,
    }


@router.post(f"{settings.api_prefix}/auth/register", status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db), response: Response = None):  # type: ignore[assignment]
    try:
        mobile = normalize_mobile_number(payload.mobile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    otp = _check_otp(db, mobile, "register", payload.otp, require_verified=True)
    if payload.purpose != "register":
        raise HTTPException(status_code=422, detail="Registration requires a registration verification code")
    if db.scalar(select(User.id).where(User.mobile == mobile)):
        raise HTTPException(status_code=409, detail=DUPLICATE_MOBILE_MESSAGE)
    email = payload.email.lower().strip() if payload.email else None
    if email and db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise HTTPException(status_code=409, detail=DUPLICATE_EMAIL_MESSAGE)
    if payload.role == "worker" and not payload.category:
        raise HTTPException(status_code=422, detail="Worker category is required")
    categories = list(dict.fromkeys(category.strip() for category in payload.categories if category.strip()))
    if payload.role == "worker":
        if payload.category and payload.category.strip() not in categories:
            categories.insert(0, payload.category.strip())
        if not categories:
            raise HTTPException(status_code=422, detail="Select at least one worker service category")
    user = User(name=payload.name.strip(), email=email, mobile=mobile, role=payload.role, password_hash=None, is_verified=True, is_active=True)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account already exists for this mobile number or email address") from exc
    if payload.role == "worker":
        db.add(WorkerProfile(user_id=user.id, category=categories[0], skills=payload.skills, experience_years=payload.experience_years, daily_pay=payload.daily_pay, availability=payload.availability, location=payload.location, verification_status="Pending", is_available=False))
        db.add_all(WorkerServiceCategory(worker_id=user.id, category=category) for category in categories)
        _notify_agency(db, "Worker approval required", f"{user.name} registered as {categories[0]}; review the application.", "worker_verification")
    else:
        db.add(SavedAddress(user_id=user.id, label="Home", address=payload.location)) if payload.location else None
    otp.consumed = True
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account already exists for this mobile number or email address") from exc
    db.refresh(user)
    return _token_response(user, db, response)


def _parse_categories_form(category: str | None, categories: list[str]) -> list[str]:
    parsed: list[str] = []
    for raw in categories:
        text_val = raw.strip()
        if not text_val:
            continue
        if text_val.startswith("["):
            try:
                loaded = json.loads(text_val)
                if isinstance(loaded, list):
                    parsed.extend(str(item).strip() for item in loaded if str(item).strip())
                    continue
            except json.JSONDecodeError:
                pass
        parsed.extend(part.strip() for part in text_val.split(",") if part.strip())
    if category and category.strip() and category.strip() not in parsed:
        parsed.insert(0, category.strip())
    return list(dict.fromkeys(parsed))


@router.post(f"{settings.api_prefix}/auth/register/worker", status_code=201)
async def register_worker_with_documents(
    mobile: str = Form(...),
    otp: str = Form(...),
    purpose: str = Form("register"),
    name: str = Form(...),
    email: str | None = Form(default=None),
    location: str = Form(""),
    category: str | None = Form(default=None),
    categories: list[str] = Form(default=[]),
    skills: str = Form(""),
    experience_years: int = Form(0),
    daily_pay: float = Form(0),
    availability: str = Form("Available"),
    id_document_type: str = Form(...),
    id_document_number: str = Form(...),
    identity_document: UploadFile = File(...),
    additional_document: UploadFile | None = File(default=None),
    profile_photo: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    response: Response = None,  # type: ignore[assignment]
):
    if purpose != "register":
        raise HTTPException(status_code=422, detail="Registration requires a registration verification code")
    try:
        clean_mobile = normalize_mobile_number(mobile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if len(otp.strip()) != 6 or not otp.strip().isdigit():
        raise HTTPException(status_code=422, detail="Enter the 6-digit verification code")
    clean_name = name.strip()
    if len(clean_name) < 2 or len(clean_name) > 160:
        raise HTTPException(status_code=422, detail="Enter your full legal name (at least 2 characters)")
    clean_email: str | None = None
    if email and email.strip():
        try:
            clean_email = _normalize_email(email)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    doc_type = id_document_type.strip()
    doc_number = id_document_number.strip()
    if not doc_type or len(doc_type) > 80:
        raise HTTPException(status_code=422, detail="Select a government-approved identity document type")
    if not doc_number or len(doc_number) < 4 or len(doc_number) > 80:
        raise HTTPException(status_code=422, detail="Enter a valid identity document number")
    if experience_years < 0 or experience_years > 60:
        raise HTTPException(status_code=422, detail="Experience years must be between 0 and 60")
    parsed_categories = _parse_categories_form(category, categories)
    if not parsed_categories:
        raise HTTPException(status_code=422, detail="Select at least one service category")

    otp_row = _check_otp(db, clean_mobile, "register", otp.strip(), require_verified=True)
    if db.scalar(select(User.id).where(User.mobile == clean_mobile)):
        raise HTTPException(status_code=409, detail=DUPLICATE_MOBILE_MESSAGE)
    if clean_email and db.scalar(select(User.id).where(func.lower(User.email) == clean_email)):
        raise HTTPException(status_code=409, detail=DUPLICATE_EMAIL_MESSAGE)

    id_suffix, id_mime, id_bytes = await _validate_uploaded_file(
        identity_document,
        ALLOWED_DOCUMENT_TYPES,
        "Upload a PDF, JPG, JPEG, or PNG identity document",
        "Identity documents must be 5 MB or smaller",
    )
    add_upload = None
    if additional_document and (additional_document.filename or "").strip():
        add_upload = await _validate_uploaded_file(
            additional_document,
            ALLOWED_DOCUMENT_TYPES,
            "Upload a PDF, JPG, JPEG, or PNG additional verification document",
            "Verification documents must be 5 MB or smaller",
        )
    photo_upload = None
    if profile_photo and (profile_photo.filename or "").strip():
        photo_upload = await _validate_uploaded_file(
            profile_photo,
            ALLOWED_PHOTO_TYPES,
            "Upload a JPG, JPEG, PNG, or WebP profile photo",
            "Profile photo must be 5 MB or smaller",
        )

    user = User(
        name=clean_name,
        email=clean_email,
        mobile=clean_mobile,
        role="worker",
        password_hash=None,
        is_verified=True,
        is_active=True,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account already exists for this mobile number or email address") from exc

    written_files: list[str] = []
    try:
        id_storage = _save_upload_bytes(user.id, id_suffix, id_bytes)
        written_files.append(id_storage)
        add_storage = None
        if add_upload:
            add_storage = _save_upload_bytes(user.id, add_upload[0], add_upload[2])
            written_files.append(add_storage)
        photo_storage = None
        if photo_upload:
            photo_storage = _save_upload_bytes(user.id, photo_upload[0], photo_upload[2])
            written_files.append(photo_storage)

        db.add(
            WorkerProfile(
                user_id=user.id,
                category=parsed_categories[0],
                skills=skills.strip(),
                experience_years=experience_years,
                daily_pay=daily_pay,
                availability=availability,
                location=location.strip(),
                id_document_type=doc_type,
                id_document_number=doc_number,
                profile_photo_path=photo_storage,
                verification_status="Pending",
                is_available=False,
            )
        )
        db.add_all(WorkerServiceCategory(worker_id=user.id, category=cat) for cat in parsed_categories)
        db.add(
            WorkerDocument(
                worker_id=user.id,
                filename=Path(identity_document.filename or id_storage).name[:255],
                storage_path=id_storage,
                content_type=id_mime,
                doc_kind="identity",
                document_type=doc_type,
            )
        )
        if add_upload and add_storage:
            db.add(
                WorkerDocument(
                    worker_id=user.id,
                    filename=Path((additional_document and additional_document.filename) or add_storage).name[:255],
                    storage_path=add_storage,
                    content_type=add_upload[1],
                    doc_kind="additional",
                    document_type="Additional Verification",
                )
            )
        _notify_agency(
            db,
            "Worker approval required",
            f"{user.name} submitted verification documents for {parsed_categories[0]}; review before approval.",
            "worker_verification",
        )
        otp_row.consumed = True
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        for fname in written_files:
            fpath = Path(settings.upload_dir).resolve() / Path(fname).name
            if fpath.exists():
                fpath.unlink()
        raise HTTPException(status_code=409, detail="An account already exists for this mobile number or email address") from exc
    except Exception:
        db.rollback()
        for fname in written_files:
            fpath = Path(settings.upload_dir).resolve() / Path(fname).name
            if fpath.exists():
                fpath.unlink()
        raise

    db.refresh(user)
    return _token_response(user, db, response)


@router.post(f"{settings.api_prefix}/auth/login")
def login_password(payload: LoginPasswordRequest, db: Session = Depends(get_db), response: Response = None):  # type: ignore[assignment]
    raise HTTPException(
        status_code=401,
        detail="Customer and worker accounts use mobile number and OTP sign-in only.",
    )


@router.post(f"{settings.api_prefix}/auth/admin/login")
def admin_login(payload: LoginPasswordRequest, db: Session = Depends(get_db), response: Response = None):  # type: ignore[assignment]
    identity = payload.email_or_id.strip().lower()
    user = db.scalar(select(User).where(or_(func.lower(User.email) == identity, func.lower(User.mobile) == identity), User.is_active.is_(True)))
    if not user or user.role != "agency" or payload.role is not None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")
    return _token_response(user, db, response)


@router.post(f"{settings.api_prefix}/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return {"message": "Signed out"}


@router.get(f"{settings.api_prefix}/auth/me")
def auth_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _user_data(user, db)


@router.post(f"{settings.api_prefix}/auth/mcp-token")
def issue_mcp_token(user: User = Depends(get_current_user)):
    """Exchange a valid Backend user JWT for a short-lived delegated MCP JWT."""
    token = create_mcp_token(
        user.id,
        user.role,
        organization_id=user.organization_id,
        name=user.name,
        is_verified=user.is_verified,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in_seconds": settings.mcp_token_expire_seconds,
    }
