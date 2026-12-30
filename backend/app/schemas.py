from datetime import datetime
import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.phone import E164_RE, INDIA_E164_RE as INDIA_MOBILE_RE, normalize_mobile_number


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not EMAIL_RE.match(cleaned):
        raise ValueError("Enter a valid email address")
    return cleaned


def _normalize_e164(value: str) -> str:
    return normalize_mobile_number(value)


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OtpSendRequest(BaseModel):
    mobile: str = Field(min_length=8, max_length=24)
    purpose: Literal["register", "login"]

    @field_validator("mobile")
    @classmethod
    def normalize_mobile(cls, value: str) -> str:
        return _normalize_e164(value)


class EmailCheckRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class OtpVerifyRequest(OtpSendRequest):
    otp: str = Field(pattern=r"^\d{6}$")


class RegisterRequest(OtpVerifyRequest):
    name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    role: Literal["customer", "worker"]
    location: str = Field(default="", max_length=240)
    category: str | None = Field(default=None, max_length=100)
    categories: list[str] = Field(default_factory=list, max_length=12)
    skills: str = Field(default="", max_length=2000)
    experience_years: int = Field(default=0, ge=0, le=60)
    daily_pay: float = Field(default=0, ge=0, le=1_000_000)
    availability: str = Field(default="Available", max_length=120)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _normalize_email(value)


class LoginPasswordRequest(BaseModel):
    email_or_id: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=72)
    role: Literal["customer", "worker"] | None = None


class BookingItemInput(BaseModel):
    service_id: int
    quantity: int = Field(default=1, ge=1, le=10)


class BookingCreate(BaseModel):
    service_id: int
    booking_type: Literal["scheduled", "instant"] = "scheduled"
    scheduled_at: datetime | None = None
    address: str = Field(min_length=4, max_length=1000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    instructions: str = Field(default="", max_length=3000)
    preferred_worker_id: str | None = Field(default=None, max_length=36)
    items: list[BookingItemInput] = Field(default_factory=list, max_length=10)

    @field_validator("longitude")
    @classmethod
    def require_coordinate_pair(cls, value: float | None, info):
        latitude = info.data.get("latitude")
        if (latitude is None) != (value is None):
            raise ValueError("Provide both latitude and longitude, or neither")
        return value

    @field_validator("scheduled_at")
    @classmethod
    def require_scheduled_time(cls, value: datetime | None, info):
        if info.data.get("booking_type") == "scheduled" and value is None:
            raise ValueError("Choose a date and time for a scheduled booking")
        return value


class BatchBookingCreate(BaseModel):
    booking_type: Literal["scheduled", "instant"] = "scheduled"
    scheduled_at: datetime | None = None
    address: str = Field(min_length=4, max_length=1000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    instructions: str = Field(default="", max_length=3000)
    items: list[BookingItemInput] = Field(min_length=1, max_length=10)

    @field_validator("longitude")
    @classmethod
    def require_coordinate_pair(cls, value: float | None, info):
        latitude = info.data.get("latitude")
        if (latitude is None) != (value is None):
            raise ValueError("Provide both latitude and longitude, or neither")
        return value

    @field_validator("scheduled_at")
    @classmethod
    def require_scheduled_time(cls, value: datetime | None, info):
        if info.data.get("booking_type") == "scheduled" and value is None:
            raise ValueError("Choose a date and time for a scheduled booking")
        return value


class BookingCancellationRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class BookingCancelOptionalRequest(BaseModel):
    reason: str = Field(default="", max_length=500)


class BookingUpdate(BaseModel):
    scheduled_at: datetime | None = None
    address: str | None = Field(default=None, min_length=4, max_length=1000)
    instructions: str | None = Field(default=None, max_length=3000)


class BookingRescheduleRequest(BaseModel):
    scheduled_at: datetime
    reason: str = Field(min_length=3, max_length=500)


class AssignmentRequest(BaseModel):
    worker_id: str


class StatusRequest(BaseModel):
    status: Literal["on_the_way", "arrived", "in_progress", "completed", "closed"]
    note: str = Field(default="", max_length=1000)
    otp: str | None = Field(default=None, max_length=6)


class OtpVerificationPayload(BaseModel):
    otp: str = Field(pattern=r"^\d{4}$")
    kind: Literal["booking", "completion"] = "booking"


class NoShowReportRequest(BaseModel):
    reason: str = Field(default="Reported no-show", min_length=3, max_length=500)


class BookingMessageCreate(BaseModel):
    message: str = Field(min_length=1, max_length=1500)


class ChargeItemInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    quantity: float = Field(gt=0, le=10000)
    unit_price: float = Field(ge=0, le=1_000_000)


class ChargeCreate(BaseModel):
    description: str = Field(min_length=3, max_length=2000)
    items: list[ChargeItemInput] = Field(default_factory=list, max_length=50)
    labour_amount: float = Field(default=0, ge=0, le=1_000_000)


class ChargeDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=1000)


class LocationUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=1_000_000)


class InvoicePlatformFeeUpdate(BaseModel):
    platform_fee: int = Field(ge=0, le=1_000_000)

    @field_validator("platform_fee", mode="before")
    @classmethod
    def validate_whole_rupee_integer(cls, value: object) -> int:
        if isinstance(value, bool):
            raise ValueError("Platform fee must be a valid whole-number rupee amount")
        if isinstance(value, float):
            raise ValueError("Platform fee must be a whole rupee amount; decimals are not allowed")
        if isinstance(value, str):
            cleaned = value.strip()
            if not re.fullmatch(r"\d+", cleaned):
                raise ValueError("Platform fee must be a non-negative whole rupee integer")
            return int(cleaned)
        if isinstance(value, int):
            return value
        raise ValueError("Platform fee must be a valid whole-number rupee amount")


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    location: str | None = Field(default=None, max_length=240)
    skills: str | None = Field(default=None, max_length=2000)
    availability: str | None = Field(default=None, max_length=120)
    categories: list[str] | None = Field(default=None, max_length=12)
    daily_pay: float | None = Field(default=None, ge=0, le=1_000_000)
    service_radius_km: int | None = Field(default=None, ge=1, le=100)
    working_hours: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=2000)


class WorkerAvailabilityUpdate(BaseModel):
    is_available: bool


class WorkerProfileLocationUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class UserLocationUpdate(BaseModel):
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    address: str = Field(min_length=2, max_length=1000)

    @field_validator("address")
    @classmethod
    def trim_address(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Enter a valid location address")
        return cleaned

    @field_validator("longitude")
    @classmethod
    def require_coordinate_pair(cls, value: float | None, info):
        latitude = info.data.get("latitude")
        if (latitude is None) != (value is None):
            raise ValueError("Provide both latitude and longitude, or neither")
        return value


class WorkerLeaveCreate(BaseModel):
    start_date: datetime
    end_date: datetime
    reason: str = Field(default="", max_length=400)

    @field_validator("end_date")
    @classmethod
    def validate_date_order(cls, value: datetime, info):
        start_date = info.data.get("start_date")
        if start_date is not None and value < start_date:
            raise ValueError("End date must be on or after the start date")
        return value


class WorkerBankAccountCreate(BaseModel):
    account_holder: str = Field(min_length=2, max_length=160)
    bank_name: str = Field(min_length=2, max_length=160)
    account_number: str = Field(min_length=4, max_length=32)
    ifsc_code: str = Field(min_length=4, max_length=20)
    upi_id: str = Field(default="", max_length=120)


class WorkerPayoutCreate(BaseModel):
    amount: float | None = Field(default=None, gt=0, le=1_000_000)
    bank_account_id: str | None = Field(default=None, max_length=36)
    period_label: str = Field(default="Direct bank payout", max_length=80)


class PayoutStatusUpdate(BaseModel):
    status: Literal["processing", "paid", "rejected"]
    reference_note: str = Field(default="", max_length=240)


class AddressCreate(BaseModel):
    label: str = Field(default="Home", min_length=1, max_length=80)
    address: str = Field(min_length=4, max_length=1000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("longitude")
    @classmethod
    def require_coordinate_pair(cls, value: float | None, info):
        if (info.data.get("latitude") is None) != (value is None):
            raise ValueError("Provide both latitude and longitude, or neither")
        return value


class ReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=2000)


class ComplaintCreate(BaseModel):
    booking_id: str | None = Field(default=None, max_length=36)
    against_user_id: str | None = Field(default=None, max_length=36)
    kind: Literal["complaint", "dispute"] = "complaint"
    category: str = Field(default="Service quality", min_length=2, max_length=80)
    severity: Literal["low", "medium", "high"] = "medium"
    description: str = Field(min_length=5, max_length=2000)


class ComplaintUpdate(BaseModel):
    status: Literal["open", "investigating", "resolved", "dismissed"]
    resolution_note: str = Field(default="", max_length=2000)


class AgentChatGatewayRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=120)
    booking_id: str | None = Field(default=None, max_length=36)
    mode: Literal["text", "voice"] = "text"
    location: str | None = Field(default=None, max_length=240)
    language: Literal["en", "ta", "hi"] = "en"


class ConversationMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    role: Literal["user"] = "user"
    booking_id: str | None = Field(default=None, max_length=36)


class AgentConfirmGatewayRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=120)
    action_id: str = Field(min_length=1, max_length=120)
    decision: Literal["approve", "reject"]
    mode: Literal["text", "voice"] = "text"
    note: str = Field(default="", max_length=500)
    language: Literal["en", "ta", "hi"] | None = None


class OtpSendResponse(BaseModel):
    message: str
    expires_in_seconds: int


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


class WorkerVerification(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str = Field(default="", max_length=1000)


class UserStatusUpdate(BaseModel):
    is_active: bool
    reason: str = Field(min_length=3, max_length=1000)


class PaymentVerification(BaseModel):
    booking_id: str = Field(min_length=1, max_length=36)
    razorpay_order_id: str = Field(min_length=1, max_length=80)
    razorpay_payment_id: str = Field(min_length=1, max_length=80)
    razorpay_signature: str = Field(min_length=1, max_length=128)


class PaymentFailureRequest(BaseModel):
    razorpay_order_id: str | None = Field(default=None, max_length=80)
    reason: str = Field(default="", max_length=240)


class RefundCreate(BaseModel):
    amount_paise: int | None = Field(default=None, ge=100)
    reason: str = Field(min_length=3, max_length=240)


class ServiceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    category: str = Field(min_length=1, max_length=100)
    subcategory: str = Field(default="General", min_length=1, max_length=100)
    worker_category: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=4000)
    base_price: float = Field(ge=0, le=1_000_000)
    is_free: bool = False
    is_featured: bool = False
    offer_label: str | None = Field(default=None, max_length=80)
    discount_percent: int = Field(default=0, ge=0, le=90)
    duration: str = Field(default="1 hour", min_length=1, max_length=80)


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    subcategory: str | None = Field(default=None, min_length=1, max_length=100)
    worker_category: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=4000)
    base_price: float | None = Field(default=None, ge=0, le=1_000_000)
    is_free: bool | None = None
    is_featured: bool | None = None
    offer_label: str | None = Field(default=None, max_length=80)
    discount_percent: int | None = Field(default=None, ge=0, le=90)
    duration: str | None = Field(default=None, min_length=1, max_length=80)
    active: bool | None = None


class CategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)
    image_key: str = Field(default="home-cleaning.webp", max_length=120)
    sort_order: int = Field(default=0, ge=0, le=1000)


class SubcategoryCreate(BaseModel):
    category_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)


class BranchCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    city: str = Field(min_length=2, max_length=120)
    address: str = Field(default="", max_length=1000)
    phone: str = Field(default="", max_length=24)
    manager_name: str = Field(default="", max_length=160)


class CampaignCreate(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    subtitle: str = Field(default="", max_length=240)
    badge: str = Field(default="OFFER", max_length=40)
    discount_text: str = Field(default="Save ₹100", max_length=60)
    target_category: str | None = Field(default=None, max_length=100)


class PlatformSettingsUpdate(BaseModel):
    commission_percent: float = Field(ge=0, le=50)
    gst_percent: float = Field(default=0, ge=0, le=28)


class DeviceTokenCreate(BaseModel):
    platform: Literal["web", "android", "ios"] = "web"
    token: str = Field(min_length=10, max_length=500)


class BookingShareRequest(BaseModel):
    regenerate: bool = False
