from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OtpSendRequest(BaseModel):
    mobile: str = Field(min_length=8, max_length=24)
    purpose: Literal["register", "login"]


class OtpVerifyRequest(OtpSendRequest):
    otp: str = Field(pattern=r"^\d{6}$")


class RegisterRequest(OtpVerifyRequest):
    name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    role: Literal["customer", "worker"]
    password: str | None = Field(default=None, min_length=8, max_length=72)
    location: str = Field(default="", max_length=240)
    category: str | None = Field(default=None, max_length=100)
    categories: list[str] = Field(default_factory=list, max_length=12)
    skills: str = Field(default="", max_length=2000)
    experience_years: int = Field(default=0, ge=0, le=60)
    daily_pay: float = Field(default=0, ge=0, le=1_000_000)
    availability: str = Field(default="Available", max_length=120)

    @field_validator("mobile")
    @classmethod
    def normalize_mobile(cls, value: str) -> str:
        value = value.replace(" ", "").replace("-", "")
        if not value.startswith("+") or not value[1:].isdigit():
            raise ValueError("Use an international mobile number such as +919876543210")
        return value


class LoginPasswordRequest(BaseModel):
    email_or_id: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=72)
    role: Literal["customer", "worker"] | None = None


class BookingCreate(BaseModel):
    service_id: int
    booking_type: Literal["scheduled", "instant"] = "scheduled"
    scheduled_at: datetime | None = None
    address: str = Field(min_length=4, max_length=1000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    instructions: str = Field(default="", max_length=3000)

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
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    location: str | None = Field(default=None, max_length=240)
    skills: str | None = Field(default=None, max_length=2000)
    availability: str | None = Field(default=None, max_length=120)
    categories: list[str] | None = Field(default=None, max_length=12)
    daily_pay: float | None = Field(default=None, ge=0, le=1_000_000)


class WorkerAvailabilityUpdate(BaseModel):
    is_available: bool


class WorkerProfileLocationUpdate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class AddressCreate(BaseModel):
    label: str = Field(default="Home", min_length=1, max_length=80)
    address: str = Field(min_length=4, max_length=1000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class ReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=2000)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class AIChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    language: Literal["en", "ta", "hi"] = "en"
    thread_id: str | None = Field(default=None, max_length=120)
    mode: Literal["text", "voice"] = "text"


class AgentChatGatewayRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=120)
    mode: Literal["text", "voice"] = "text"
    location: str | None = Field(default=None, max_length=240)
    language: Literal["en", "ta", "hi"] = "en"


class AgentConfirmGatewayRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=120)
    action_id: str = Field(min_length=1, max_length=120)
    decision: Literal["approve", "reject"]
    mode: Literal["text", "voice"] = "text"
    note: str = Field(default="", max_length=500)


class AISearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=10)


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


class RefundCreate(BaseModel):
    amount_paise: int | None = Field(default=None, ge=100)
    reason: str = Field(min_length=3, max_length=240)


class ServiceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    category: str = Field(min_length=1, max_length=100)
    worker_category: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=4000)
    base_price: float = Field(ge=0, le=1_000_000)
    is_free: bool = False
    duration: str = Field(default="1 hour", min_length=1, max_length=80)


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    worker_category: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=4000)
    base_price: float | None = Field(default=None, ge=0, le=1_000_000)
    is_free: bool | None = None
    duration: str | None = Field(default=None, min_length=1, max_length=80)
    active: bool | None = None
