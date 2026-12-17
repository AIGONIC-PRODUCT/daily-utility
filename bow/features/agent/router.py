from dataclasses import dataclass
import re
from typing import Literal

IntentType = Literal[
    "confirm",
    "reject",
    "greeting",
    "help",
    "booking_status",
    "booking_cancel",
    "booking_create",
    "service_search",
    "general",
]
SentimentType = Literal["urgent", "frustrated", "positive", "neutral"]

_APPROVE_PHRASES = frozenset({
    "yes",
    "y",
    "confirm",
    "ok",
    "okay",
    "sure",
    "book it",
    "go ahead",
    "proceed",
    "approve",
})
_REJECT_PHRASES = frozenset({
    "no",
    "n",
    "cancel",
    "stop",
    "reject",
    "abort",
    "nevermind",
    "never mind",
})
_GREETING_PHRASES = frozenset({
    "hi",
    "hello",
    "hey",
    "hii",
    "hlo",
    "good morning",
    "good afternoon",
    "good evening",
    "namaste",
    "vanakkam",
})
_HELP_PHRASES = frozenset({
    "help",
    "what can you do",
    "how does this work",
    "menu",
    "options",
})

_URGENT_PATTERN = re.compile(
    r"\b(urgent|urgently|emergency|asap|immediately|right now|flooding|burst|sparking|smoke|leaking badly)\b"
)
_FRUSTRATED_PATTERN = re.compile(
    r"\b(angry|frustrated|terrible|worst|still waiting|no one came|nobody came|annoyed|useless|bad service|disappointed)\b"
)
_POSITIVE_PATTERN = re.compile(r"\b(thanks|thank you|great|awesome|perfect|nice)\b")

_CATEGORY_KEYWORDS = {
    "Plumbing": ("plumber", "plumbing", "pipe", "leak", "tap", "drain", "sink", "toilet"),
    "Electrical": ("electrician", "electrical", "wiring", "switch", "fan", "light", "power"),
    "AC technician": ("ac", "air conditioner", "cooling", "ac repair"),
    "Home cleaning": ("clean", "cleaning", "deep clean", "housekeeping"),
    "Elder care": ("elder", "elderly", "senior", "caregiver"),
}


@dataclass(frozen=True)
class IntentSentimentResult:
    """Sub-millisecond intent + sentiment classification for fast-path routing."""

    intent: IntentType
    sentiment: SentimentType
    fast_path: bool
    needs_full_context: bool
    detected_category: str | None = None


def _detect_sentiment(lowered: str) -> SentimentType:
    if _URGENT_PATTERN.search(lowered):
        return "urgent"
    if _FRUSTRATED_PATTERN.search(lowered):
        return "frustrated"
    if _POSITIVE_PATTERN.search(lowered):
        return "positive"
    return "neutral"


def _detect_category(lowered: str) -> str | None:
    for category, keywords in _CATEGORY_KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(kw)}\b", lowered) for kw in keywords):
            return category
    return None


def classify_intent_and_sentiment(
    message: str,
    *,
    has_pending_action: bool = False,
) -> IntentSentimentResult:
    """Classify user message intent and sentiment deterministically without an extra LLM hop."""
    cleaned = re.sub(r"[!?.]+$", "", message.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned)
    sentiment = _detect_sentiment(cleaned)
    category = _detect_category(cleaned)

    if has_pending_action:
        if cleaned in _APPROVE_PHRASES:
            return IntentSentimentResult(
                intent="confirm",
                sentiment=sentiment,
                fast_path=True,
                needs_full_context=False,
            )
        if cleaned in _REJECT_PHRASES:
            return IntentSentimentResult(
                intent="reject",
                sentiment=sentiment,
                fast_path=True,
                needs_full_context=False,
            )

    # Only use greeting/help fast-path when sentiment is NOT urgent or frustrated
    if sentiment not in {"urgent", "frustrated"}:
        if cleaned in _GREETING_PHRASES:
            return IntentSentimentResult(
                intent="greeting",
                sentiment=sentiment,
                fast_path=True,
                needs_full_context=False,
            )
        if cleaned in _HELP_PHRASES:
            return IntentSentimentResult(
                intent="help",
                sentiment=sentiment,
                fast_path=True,
                needs_full_context=False,
            )

    if re.search(r"\b(cancel|abort)\b", cleaned) and "booking" in cleaned:
        return IntentSentimentResult(
            intent="booking_cancel",
            sentiment=sentiment,
            fast_path=False,
            needs_full_context=True,
            detected_category=category,
        )

    if re.search(r"\b(my bookings?|booking status|track|where is|upcoming)\b", cleaned):
        return IntentSentimentResult(
            intent="booking_status",
            sentiment=sentiment,
            fast_path=False,
            needs_full_context=True,
            detected_category=category,
        )

    if re.search(r"\b(book|order|hire|schedule|need a|send a)\b", cleaned) or category is not None:
        return IntentSentimentResult(
            intent="booking_create",
            sentiment=sentiment,
            fast_path=False,
            needs_full_context=True,
            detected_category=category,
        )

    if re.search(r"\b(find|search|available|services?|price|cost)\b", cleaned):
        return IntentSentimentResult(
            intent="service_search",
            sentiment=sentiment,
            fast_path=False,
            needs_full_context=True,
            detected_category=category,
        )

    return IntentSentimentResult(
        intent="general",
        sentiment=sentiment,
        fast_path=False,
        needs_full_context=True,
        detected_category=category,
    )
