"""Persistent PostgreSQL chatbot conversation memory service.

Enforces strict user ownership, isolates conversations per booking, archives
conversations automatically when a booking completes (never deleting history),
and uses Redis strictly as an optional read-through/write-invalidate cache.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Booking, ConversationMessage, ConversationSession, Service, User
from app.services import conversation_cache

CONTEXT_WINDOW_MESSAGES = 16


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _estimate_tokens(text_value: str) -> int:
    return max(1, (len(text_value or "") + 3) // 4)


def make_scoped_thread_id(user_id: str, thread_id: str) -> str:
    return f"{user_id}:{thread_id}"


def _booking_metadata(db: Session, booking_id: str | None) -> dict[str, Any]:
    if not booking_id:
        return {"booking_id": None, "booking_code": None, "booking_status": None, "service_name": None}
    booking = db.get(Booking, booking_id)
    if not booking:
        return {"booking_id": booking_id, "booking_code": None, "booking_status": None, "service_name": None}
    service = db.get(Service, booking.service_id) if booking.service_id is not None else None
    return {
        "booking_id": booking.id,
        "booking_code": booking.code,
        "booking_status": booking.status,
        "service_name": service.name if service else None,
    }


def _verify_booking_access(db: Session, user: User, booking_ref: str) -> Booking:
    booking = db.scalar(select(Booking).where(or_(Booking.id == booking_ref, Booking.code == booking_ref)))
    if not booking:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if user.role == "agency":
        return booking
    if user.id not in {booking.customer_id, booking.worker_id}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this booking")
    return booking


def serialize_session(db: Session, session: ConversationSession) -> dict[str, Any]:
    meta = _booking_metadata(db, session.booking_id)
    last_msg = db.scalar(
        select(ConversationMessage.content)
        .where(ConversationMessage.session_id == session.id)
        .order_by(ConversationMessage.seq.desc())
        .limit(1)
    )
    preview = (last_msg or "").strip()[:140]
    return {
        "id": session.id,
        "conversation_id": session.id,
        "thread_id": session.thread_id,
        "user_id": session.user_id,
        "booking_id": meta["booking_id"],
        "booking_code": meta["booking_code"],
        "booking_status": meta["booking_status"],
        "service_name": meta["service_name"],
        "status": session.status,
        "mode": session.mode,
        "language": session.language,
        "message_count": session.message_count,
        "rolling_summary": session.rolling_summary or "",
        "last_message_preview": preview,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "updated_at": session.updated_at.isoformat() if session.updated_at else None,
        "closed_at": session.closed_at.isoformat() if session.closed_at else None,
    }


def get_or_create_session(
    db: Session,
    user: User,
    thread_id: str | None = None,
    *,
    booking_id: str | None = None,
    mode: str = "text",
    language: str = "en",
) -> ConversationSession:
    booking: Booking | None = None
    if booking_id:
        booking = _verify_booking_access(db, user, booking_id.strip())

    clean_thread = (thread_id or "").strip()
    if clean_thread:
        scoped = make_scoped_thread_id(user.id, clean_thread)
        existing = db.scalar(select(ConversationSession).where(ConversationSession.scoped_thread_id == scoped))
        if existing:
            if existing.user_id != user.id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
            if booking and existing.booking_id and existing.booking_id != booking.id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This conversation belongs to a different booking.",
                )
            if booking and not existing.booking_id:
                existing.booking_id = booking.id
                if booking.status in {"completed", "closed"} and existing.status == "active":
                    existing.status = "completed"
                    existing.closed_at = _now_utc()
                db.commit()
                db.refresh(existing)
                conversation_cache.invalidate_conversation_cache(user.id, existing.thread_id)
            return existing
        # Also prevent colliding with another user's raw thread_id if somehow reused
        other = db.scalar(
            select(ConversationSession.id).where(
                ConversationSession.thread_id == clean_thread,
                ConversationSession.user_id != user.id,
            )
        )
        if other:
            clean_thread = f"chat-{uuid4().hex[:12]}"
    elif booking is not None:
        # Deterministic reuse: each booking gets its own persistent conversation thread per user.
        existing_for_booking = db.scalar(
            select(ConversationSession)
            .where(
                ConversationSession.user_id == user.id,
                ConversationSession.booking_id == booking.id,
            )
            .order_by(ConversationSession.updated_at.desc())
            .limit(1)
        )
        if existing_for_booking:
            return existing_for_booking
        clean_thread = f"booking-{booking.code.lower().replace('#', '').replace(' ', '-')}-{uuid4().hex[:6]}"
    else:
        clean_thread = f"chat-{uuid4().hex[:12]}"

    now = _now_utc()
    initial_status = "completed" if (booking and booking.status in {"completed", "closed"}) else "active"
    session = ConversationSession(
        scoped_thread_id=make_scoped_thread_id(user.id, clean_thread),
        user_id=user.id,
        thread_id=clean_thread,
        booking_id=booking.id if booking else None,
        organization_id=user.organization_id,
        mode=mode if mode in {"text", "voice"} else "text",
        language=language if language in {"en", "ta", "hi"} else "en",
        status=initial_status,
        created_at=now,
        updated_at=now,
        closed_at=now if initial_status == "completed" else None,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    conversation_cache.invalidate_conversation_cache(user.id, session.thread_id)
    return session


def append_message(
    db: Session,
    session: ConversationSession,
    role: str,
    content: str,
    *,
    status_label: str = "completed",
) -> ConversationMessage:
    clean = (content or "").strip()
    if not clean:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Message content cannot be empty")
    if role not in {"user", "assistant", "system"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid message sender role")

    last_seq = db.scalar(
        select(func.coalesce(func.max(ConversationMessage.seq), 0)).where(ConversationMessage.session_id == session.id)
    ) or 0
    now = _now_utc()
    msg = ConversationMessage(
        session_id=session.id,
        seq=int(last_seq) + 1,
        role=role,
        content=clean,
        status=status_label,
        token_estimate=_estimate_tokens(clean),
        created_at=now,
    )
    db.add(msg)
    session.message_count = int(session.message_count or 0) + 1
    session.total_tokens = int(session.total_tokens or 0) + msg.token_estimate
    session.updated_at = now
    db.flush()

    # Keep a compact rolling summary for long conversations so context stays bounded.
    if session.message_count > CONTEXT_WINDOW_MESSAGES:
        older = db.scalars(
            select(ConversationMessage)
            .where(
                ConversationMessage.session_id == session.id,
                ConversationMessage.seq <= msg.seq - CONTEXT_WINDOW_MESSAGES,
                ConversationMessage.is_summarized.is_(False),
            )
            .order_by(ConversationMessage.seq.asc())
        ).all()
        if older:
            snippets = [f"{m.role}: {m.content[:120]}" for m in older]
            combined = " | ".join(filter(None, [session.rolling_summary.strip(), *snippets]))
            session.rolling_summary = combined[-1800:]
            session.summary_through_seq = older[-1].seq
            session.summary_updated_at = now
            for m in older:
                m.is_summarized = True

    db.commit()
    db.refresh(msg)
    conversation_cache.invalidate_conversation_cache(session.user_id, session.thread_id)
    return msg


def build_context_window(db: Session, session: ConversationSession, max_messages: int = CONTEXT_WINDOW_MESSAGES) -> dict[str, Any]:
    rows = db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.session_id == session.id)
        .order_by(ConversationMessage.seq.desc())
        .limit(max_messages)
    ).all()
    rows.reverse()
    return {
        "summary": session.rolling_summary or "",
        "messages": [
            {"role": m.role, "content": m.content, "seq": m.seq, "created_at": m.created_at.isoformat() if m.created_at else None}
            for m in rows
        ],
    }


def list_user_sessions(
    db: Session,
    user: User,
    *,
    status_filter: str = "all",
    booking_id: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    safe_status = status_filter if status_filter in {"all", "active", "completed", "archived"} else "all"
    safe_limit = max(1, min(limit, 100))

    if not booking_id:
        cached = conversation_cache.get_cached_user_sessions(user.id, safe_status)
        if cached is not None:
            return {**cached, "cache_hit": True}

    stmt = select(ConversationSession).where(ConversationSession.user_id == user.id)
    if safe_status == "active":
        stmt = stmt.where(ConversationSession.status == "active")
    elif safe_status in {"completed", "archived"}:
        stmt = stmt.where(ConversationSession.status.in_(["completed", "archived"]))
    if booking_id:
        booking = _verify_booking_access(db, user, booking_id.strip())
        stmt = stmt.where(ConversationSession.booking_id == booking.id)

    rows = db.scalars(stmt.order_by(ConversationSession.updated_at.desc()).limit(safe_limit)).all()
    payload = {
        "sessions": [serialize_session(db, row) for row in rows],
        "cache_hit": False,
        "source": "postgres",
    }
    if not booking_id:
        conversation_cache.set_cached_user_sessions(user.id, safe_status, payload)
    return payload


def get_session_messages(db: Session, user: User, thread_id: str) -> dict[str, Any]:
    clean_thread = (thread_id or "").strip()
    cached = conversation_cache.get_cached_session_messages(user.id, clean_thread)
    if cached is not None:
        return {**cached, "cache_hit": True}

    scoped = make_scoped_thread_id(user.id, clean_thread)
    session = db.scalar(
        select(ConversationSession).where(
            ConversationSession.scoped_thread_id == scoped,
            ConversationSession.user_id == user.id,
        )
    )
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    rows = db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.session_id == session.id)
        .order_by(ConversationMessage.seq.asc())
    ).all()
    meta = _booking_metadata(db, session.booking_id)
    payload = {
        "conversation_id": session.id,
        "thread_id": session.thread_id,
        "status": session.status,
        "booking_id": meta["booking_id"],
        "booking_code": meta["booking_code"],
        "booking_status": meta["booking_status"],
        "service_name": meta["service_name"],
        "rolling_summary": session.rolling_summary or "",
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "updated_at": session.updated_at.isoformat() if session.updated_at else None,
        "closed_at": session.closed_at.isoformat() if session.closed_at else None,
        "messages": [
            {
                "id": m.id,
                "seq": m.seq,
                "role": m.role,
                "sender_type": "customer" if m.role == "user" else "chatbot",
                "content": m.content,
                "status": m.status,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in rows
        ],
        "cache_hit": False,
        "source": "postgres",
    }
    conversation_cache.set_cached_session_messages(user.id, clean_thread, payload)
    return payload


def archive_booking_conversations(db: Session, booking_id: str) -> int:
    """Mark conversations linked to a completed booking as completed/archived without deleting history."""
    sessions = db.scalars(
        select(ConversationSession).where(
            ConversationSession.booking_id == booking_id,
            ConversationSession.status == "active",
        )
    ).all()
    if not sessions:
        return 0
    now = _now_utc()
    affected: list[tuple[str, str]] = []
    for session in sessions:
        session.status = "completed"
        session.closed_at = now
        session.updated_at = now
        affected.append((session.user_id, session.thread_id))
    db.flush()
    for user_id, thread_id in affected:
        conversation_cache.invalidate_conversation_cache(user_id, thread_id)
    return len(affected)
