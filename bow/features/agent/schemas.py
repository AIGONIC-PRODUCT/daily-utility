from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=120)
    booking_id: str | None = Field(default=None, max_length=36)
    mode: Literal["text", "voice"] = "text"
    location: str | None = Field(default=None, max_length=240)
    language: Literal["en", "ta", "hi"] = "en"


class AgentConfirmRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=120)
    action_id: str = Field(min_length=1, max_length=120)
    decision: Literal["approve", "reject"]
    mode: Literal["text", "voice"] = "text"
    note: str = Field(default="", max_length=500)
    language: Literal["en", "ta", "hi"] | None = None


class PendingAction(BaseModel):
    action_id: str
    tool_name: str
    summary: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class UICard(BaseModel):
    type: Literal["services", "booking", "confirmation", "bookings_list", "info"]
    title: str
    subtitle: str = ""
    items: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)


class AgentResponse(BaseModel):
    thread_id: str
    status: Literal["completed", "awaiting_confirmation", "degraded"]
    mode: Literal["text", "voice"]
    reply: str
    spoken_text: str
    ui_card: UICard | None = None
    pending_action: PendingAction | None = None
    model: str
    tools_used: list[str] = Field(default_factory=list)
    intent: str = "general"
    sentiment: str = "neutral"
    fast_path_used: bool = False
    agent_role: str = "customer"
    token_usage: dict[str, Any] | None = None
    turn_persisted: bool = False
