from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data

router = APIRouter()

@router.get(f"{settings.api_prefix}/auth/config")
def auth_config():
    return {"test_logins_enabled": settings.test_logins_enabled}


@router.post(f"{settings.api_prefix}/auth/otp/send", response_model=OtpSendResponse)
def send_otp(payload: OtpSendRequest, db: Session = Depends(get_db)):
    mobile = payload.mobile.replace(" ", "").replace("-", "")
    if not mobile.startswith("+") or not mobile[1:].isdigit():
        raise HTTPException(status_code=422, detail="Use an international mobile number such as +919876543210")
    if payload.purpose == "register" and db.scalar(select(User.id).where(User.mobile == mobile)):
        raise HTTPException(status_code=409, detail="An account already exists for this mobile number")
    if payload.purpose == "login" and not db.scalar(select(User.id).where(User.mobile == mobile, User.is_active.is_(True))):
        raise HTTPException(status_code=404, detail="No active account was found for this mobile number")
    if payload.purpose == "login" and db.scalar(select(User.id).where(User.mobile == mobile, User.role == "agency")):
        raise HTTPException(status_code=403, detail="Agency accounts must sign in with private credentials")
    latest = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile, OtpCode.purpose == payload.purpose).order_by(OtpCode.created_at.desc()).limit(1))
    if latest and (now_utc() - _aware(latest.created_at)).total_seconds() < settings.otp_resend_cooldown_seconds:
        raise HTTPException(status_code=429, detail="Please wait before requesting another code")
    code = new_otp()
    row = OtpCode(mobile=mobile, purpose=payload.purpose, code_hash=otp_hash(mobile, payload.purpose, code), expires_at=now_utc() + timedelta(minutes=settings.otp_expire_minutes))
    db.add(row)
    db.commit()
    try:
        _send_otp_sms(mobile, code)
    except HTTPException:
        db.delete(row)
        db.commit()
        raise
    return {"message": "Verification code sent", "expires_in_seconds": settings.otp_expire_minutes * 60}


@router.post(f"{settings.api_prefix}/auth/otp/verify")
def verify_otp(payload: OtpVerifyRequest, db: Session = Depends(get_db)):
    mobile = payload.mobile.replace(" ", "").replace("-", "")
    row = _check_otp(db, mobile, payload.purpose, payload.otp)
    if payload.purpose == "register":
        row.verified = True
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
    return _token_response(user, db)


@router.post(f"{settings.api_prefix}/auth/login/otp")
def login_otp(payload: OtpVerifyRequest, db: Session = Depends(get_db)):
    if payload.purpose != "login":
        raise HTTPException(status_code=422, detail="Login requires an OTP sent for login")
    mobile = payload.mobile.replace(" ", "").replace("-", "")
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
    return _token_response(user, db)


@router.post(f"{settings.api_prefix}/auth/register", status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    mobile = payload.mobile.replace(" ", "").replace("-", "")
    otp = _check_otp(db, mobile, "register", payload.otp, require_verified=True)
    if payload.purpose != "register":
        raise HTTPException(status_code=422, detail="Registration requires a registration verification code")
    if db.scalar(select(User.id).where(User.mobile == mobile)):
        raise HTTPException(status_code=409, detail="An account already exists for this mobile number")
    email = payload.email.lower().strip() if payload.email else None
    if email and db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account already exists for this email address")
    if payload.role == "worker" and not payload.category:
        raise HTTPException(status_code=422, detail="Worker category is required")
    categories = list(dict.fromkeys(category.strip() for category in payload.categories if category.strip()))
    if payload.role == "worker":
        if payload.category and payload.category.strip() not in categories:
            categories.insert(0, payload.category.strip())
        if not categories:
            raise HTTPException(status_code=422, detail="Select at least one worker service category")
    user = User(name=payload.name.strip(), email=email, mobile=mobile, role=payload.role, password_hash=hash_password(payload.password) if payload.password else None, is_verified=True, is_active=True)
    db.add(user)
    db.flush()
    if payload.role == "worker":
        db.add(WorkerProfile(user_id=user.id, category=categories[0], skills=payload.skills, experience_years=payload.experience_years, daily_pay=payload.daily_pay, availability=payload.availability, location=payload.location, verification_status="Pending", is_available=False))
        db.add_all(WorkerServiceCategory(worker_id=user.id, category=category) for category in categories)
        _notify_agency(db, "Worker approval required", f"{user.name} registered as {payload.category}; review the application.", "worker_verification")
    else:
        db.add(SavedAddress(user_id=user.id, label="Home", address=payload.location)) if payload.location else None
    otp.consumed = True
    db.commit()
    db.refresh(user)
    return _token_response(user, db)


@router.post(f"{settings.api_prefix}/auth/login")
def login_password(payload: LoginPasswordRequest, db: Session = Depends(get_db)):
    identity = payload.email_or_id.strip().lower()
    user = db.scalar(select(User).where(or_(func.lower(User.email) == identity, func.lower(User.mobile) == identity), User.is_active.is_(True)))
    if not user or user.role == "agency" or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    allowed_test_accounts = {
        ("customer", settings.test_customer_email.strip().lower(), settings.test_customer_mobile.replace(" ", "").replace("-", "")),
        ("worker", settings.test_worker_email.strip().lower(), settings.test_worker_mobile.replace(" ", "").replace("-", "")),
    }
    account_is_seeded = (user.role, (user.email or "").lower(), user.mobile) in allowed_test_accounts
    if not settings.test_logins_enabled or not account_is_seeded or payload.role != user.role:
        raise HTTPException(status_code=401, detail="Invalid credentials. Customer and worker accounts use OTP sign-in.")
    return _token_response(user, db)


@router.post(f"{settings.api_prefix}/auth/admin/login")
def admin_login(payload: LoginPasswordRequest, db: Session = Depends(get_db)):
    identity = payload.email_or_id.strip().lower()
    user = db.scalar(select(User).where(or_(func.lower(User.email) == identity, func.lower(User.mobile) == identity), User.is_active.is_(True)))
    if not user or user.role != "agency" or payload.role is not None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")
    return _token_response(user, db)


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
