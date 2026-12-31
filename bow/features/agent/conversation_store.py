from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import anyio
import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    select,
)
from sqlalchemy.orm import Session

from config.database import SessionLocal
from config.logging_setup import get_logger, set_request_stage
from features.agent.optimizer import estimate_tokens

logger = get_logger("agent.conversation_store")

_metadata = MetaData()

conversation_session_table = Table(
    "conversation_session",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("scoped_thread_id", String(180), unique=True, nullable=False),
    Column("user_id", String(36), nullable=False),
    Column("thread_id", String(120), nullable=False),
    Column("booking_id", String(36), nullable=True),
    Column("organization_id", String(64), nullable=True),
    Column("mode", String(16), nullable=False),
    Column("language", String(8), nullable=False),
    Column("status", String(32), nullable=False),
    Column("rolling_summary", Text, nullable=False),
    Column("summary_through_seq", Integer, nullable=False),
    Column("summary_token_count", Integer, nullable=False),
    Column("summary_updated_at", DateTime(timezone=True), nullable=True),
    Column("active_state", JSON, nullable=False),
    Column("message_count", Integer, nullable=False),
    Column("total_input_tokens", Integer, nullable=False),
    Column("total_output_tokens", Integer, nullable=False),
    Column("total_cached_input_tokens", Integer, nullable=False),
    Column("total_tokens", Integer, nullable=False),
    Column("total_tool_calls", Integer, nullable=False),
    Column("total_iterations", Integer, nullable=False),
    Column("estimated_cost_usd", Numeric(12, 6), nullable=False),
    Column("last_model", String(100), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("closed_at", DateTime(timezone=True), nullable=True),
)

message_table = Table(
    "message",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("session_id", String(36), ForeignKey("conversation_session.id", ondelete="CASCADE"), nullable=False),
    Column("seq", Integer, nullable=False),
    Column("role", String(24), nullable=False),
    Column("content", Text, nullable=False),
    Column("spoken_text", Text, nullable=True),
    Column("tool_name", String(120), nullable=True),
    Column("tool_call_id", String(120), nullable=True),
    Column("status", String(32), nullable=False),
    Column("token_estimate", Integer, nullable=False),
    Column("is_summarized", Boolean, nullable=False),
    Column("is_pruned", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

message_metadata_table = Table(
    "message_metadata",
    _metadata,
    Column("id", String(36), primary_key=True),
    Column("message_id", String(36), ForeignKey("message.id", ondelete="CASCADE"), unique=True, nullable=False),
    Column("session_id", String(36), ForeignKey("conversation_session.id", ondelete="CASCADE"), nullable=False),
    Column("request_id", String(64), nullable=False),
    Column("model", String(100), nullable=False),
    Column("intent", String(48), nullable=False),
    Column("sentiment", String(24), nullable=False),
    Column("fast_path_used", Boolean, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cached_input_tokens", Integer, nullable=False),
    Column("total_tokens", Integer, nullable=False),
    Column("agent_iterations", Integer, nullable=False),
    Column("tool_call_count", Integer, nullable=False),
    Column("tools_used", JSON, nullable=False),
    Column("latency_ms", Numeric(10, 2), nullable=False),
    Column("estimated_cost_usd", Numeric(12, 6), nullable=False),
    Column("cache_hits", JSON, nullable=False),
    Column("budget_snapshot", JSON, nullable=False),
    Column("ui_card", JSON, nullable=True),
    Column("pending_action", JSON, nullable=True),
    Column("task_succeeded", Boolean, nullable=False),
    Column("error_code", String(64), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _session_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["estimated_cost_usd"] = float(d.get("estimated_cost_usd") or 0.0)
    return d


class ConversationStore:
    """Stores and manages conversation_session, message, and message_metadata rows."""

    def __init__(self, session_factory: Any = None) -> None:
        self._session_factory = session_factory

    def _get_db(self) -> Session | None:
        factory = self._session_factory if self._session_factory is not None else SessionLocal
        if factory is None:
            return None
        return factory()

    def _ensure_session_sync(
        self,
        *,
        scoped_thread_id: str,
        user_id: str,
        thread_id: str,
        organization_id: str | None,
        mode: str,
        language: str | None,
        model: str,
        booking_id: str | None = None,
    ) -> dict[str, Any] | None:
        db = self._get_db()
        if db is None:
            return None
        now = _now_utc()
        with db:
            row = db.execute(
                select(conversation_session_table).where(
                    conversation_session_table.c.scoped_thread_id == scoped_thread_id
                )
            ).mappings().first()
            if row:
                resolved_language = language or row["language"] or "en"
                resolved_booking = row["booking_id"] or booking_id
                db.execute(
                    conversation_session_table.update()
                    .where(conversation_session_table.c.id == row["id"])
                    .values(
                        mode=mode,
                        language=resolved_language,
                        booking_id=resolved_booking,
                        updated_at=now,
                    )
                )
                db.commit()
                updated = _session_dict(row)
                updated["mode"] = mode
                updated["language"] = resolved_language
                updated["booking_id"] = resolved_booking
                return updated

            session_id = str(uuid4())
            resolved_language = language or "en"
            payload = {
                "id": session_id,
                "scoped_thread_id": scoped_thread_id,
                "user_id": user_id,
                "thread_id": thread_id,
                "booking_id": booking_id,
                "organization_id": organization_id,
                "mode": mode,
                "language": resolved_language,
                "status": "active",
                "rolling_summary": "",
                "summary_through_seq": 0,
                "summary_token_count": 0,
                "summary_updated_at": None,
                "active_state": {},
                "message_count": 0,
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_cached_input_tokens": 0,
                "total_tokens": 0,
                "total_tool_calls": 0,
                "total_iterations": 0,
                "estimated_cost_usd": 0.0,
                "last_model": model,
                "created_at": now,
                "updated_at": now,
                "closed_at": None,
            }
            db.execute(conversation_session_table.insert().values(**payload))
            db.commit()
            return payload

    def _record_turn_sync(
        self,
        *,
        session_id: str,
        user_text: str,
        assistant_text: str,
        spoken_text: str | None,
        status: str,
        model: str,
        mode: str,
        language: str,
        request_id: str,
        intent: str,
        sentiment: str,
        fast_path_used: bool,
        input_tokens: int,
        output_tokens: int,
        cached_input_tokens: int,
        total_tokens: int,
        agent_iterations: int,
        tools_used: list[str],
        latency_ms: float,
        estimated_cost_usd: float,
        cache_hits: dict[str, Any],
        budget_snapshot: dict[str, Any],
        ui_card: dict[str, Any] | None,
        pending_action: dict[str, Any] | None,
        active_state_patch: dict[str, Any] | None,
        task_succeeded: bool = True,
        error_code: str | None = None,
    ) -> dict[str, Any] | None:
        db = self._get_db()
        if db is None:
            return None
        now = _now_utc()
        with db:
            sess = db.execute(
                select(conversation_session_table).where(conversation_session_table.c.id == session_id)
            ).mappings().first()
            if not sess:
                return None

            max_seq = db.execute(
                select(sa.func.coalesce(sa.func.max(message_table.c.seq), 0)).where(
                    message_table.c.session_id == session_id
                )
            ).scalar_one()

            user_seq = int(max_seq) + 1
            asst_seq = user_seq + 1
            user_msg_id = str(uuid4())
            asst_msg_id = str(uuid4())

            db.execute(
                message_table.insert(),
                [
                    {
                        "id": user_msg_id,
                        "session_id": session_id,
                        "seq": user_seq,
                        "role": "user",
                        "content": user_text,
                        "spoken_text": None,
                        "tool_name": None,
                        "tool_call_id": None,
                        "status": "completed",
                        "token_estimate": estimate_tokens(user_text),
                        "is_summarized": False,
                        "is_pruned": False,
                        "created_at": now,
                    },
                    {
                        "id": asst_msg_id,
                        "session_id": session_id,
                        "seq": asst_seq,
                        "role": "assistant",
                        "content": assistant_text,
                        "spoken_text": spoken_text,
                        "tool_name": tools_used[-1] if tools_used else None,
                        "tool_call_id": None,
                        "status": status,
                        "token_estimate": estimate_tokens(assistant_text),
                        "is_summarized": False,
                        "is_pruned": False,
                        "created_at": now,
                    },
                ],
            )

            meta_id = str(uuid4())
            db.execute(
                message_metadata_table.insert().values(
                    id=meta_id,
                    message_id=asst_msg_id,
                    session_id=session_id,
                    request_id=request_id or "",
                    model=model,
                    intent=intent,
                    sentiment=sentiment,
                    fast_path_used=fast_path_used,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cached_input_tokens=cached_input_tokens,
                    total_tokens=total_tokens,
                    agent_iterations=agent_iterations,
                    tool_call_count=len(tools_used),
                    tools_used=tools_used,
                    latency_ms=round(latency_ms, 2),
                    estimated_cost_usd=round(estimated_cost_usd, 6),
                    cache_hits=cache_hits,
                    budget_snapshot=budget_snapshot,
                    ui_card=ui_card,
                    pending_action=pending_action,
                    task_succeeded=task_succeeded,
                    error_code=error_code,
                    created_at=now,
                )
            )

            merged_state = dict(sess["active_state"] or {})
            if active_state_patch:
                merged_state.update({k: v for k, v in active_state_patch.items() if v is not None})
            if pending_action:
                merged_state["pending_action_id"] = pending_action.get("action_id")
            else:
                merged_state.pop("pending_action_id", None)

            db.execute(
                conversation_session_table.update()
                .where(conversation_session_table.c.id == session_id)
                .values(
                    mode=mode,
                    language=language,
                    status=status,
                    active_state=merged_state,
                    message_count=int(sess["message_count"] or 0) + 2,
                    total_input_tokens=int(sess["total_input_tokens"] or 0) + input_tokens,
                    total_output_tokens=int(sess["total_output_tokens"] or 0) + output_tokens,
                    total_cached_input_tokens=int(sess["total_cached_input_tokens"] or 0) + cached_input_tokens,
                    total_tokens=int(sess["total_tokens"] or 0) + total_tokens,
                    total_tool_calls=int(sess["total_tool_calls"] or 0) + len(tools_used),
                    total_iterations=int(sess["total_iterations"] or 0) + agent_iterations,
                    estimated_cost_usd=round(float(sess["estimated_cost_usd"] or 0.0) + estimated_cost_usd, 6),
                    last_model=model,
                    updated_at=now,
                )
            )
            db.commit()
            return {"session_id": session_id, "user_seq": user_seq, "assistant_seq": asst_seq, "message_id": asst_msg_id}

    def _get_unsummarized_messages_sync(self, session_id: str) -> list[dict[str, Any]]:
        db = self._get_db()
        if db is None:
            return []
        with db:
            rows = db.execute(
                select(message_table)
                .where(
                    message_table.c.session_id == session_id,
                    message_table.c.is_summarized.is_(False),
                )
                .order_by(message_table.c.seq.asc())
            ).mappings().all()
            return [dict(r) for r in rows]

    def _apply_summary_sync(
        self,
        *,
        session_id: str,
        rolling_summary: str,
        through_seq: int,
        active_state: dict[str, Any] | None = None,
    ) -> None:
        db = self._get_db()
        if db is None:
            return
        now = _now_utc()
        with db:
            db.execute(
                message_table.update()
                .where(
                    message_table.c.session_id == session_id,
                    message_table.c.seq <= through_seq,
                )
                .values(is_summarized=True)
            )
            update_vals: dict[str, Any] = {
                "rolling_summary": rolling_summary,
                "summary_through_seq": through_seq,
                "summary_token_count": estimate_tokens(rolling_summary),
                "summary_updated_at": now,
                "updated_at": now,
            }
            if active_state is not None:
                update_vals["active_state"] = active_state
            db.execute(
                conversation_session_table.update()
                .where(conversation_session_table.c.id == session_id)
                .values(**update_vals)
            )
            db.commit()

    def _list_sessions_sync(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        db = self._get_db()
        if db is None:
            return []
        with db:
            rows = db.execute(
                select(conversation_session_table)
                .where(conversation_session_table.c.user_id == user_id)
                .order_by(conversation_session_table.c.updated_at.desc())
                .limit(max(1, min(limit, 100)))
            ).mappings().all()
            return [_session_dict(r) for r in rows]

    def _get_session_with_messages_sync(self, scoped_thread_id: str) -> dict[str, Any] | None:
        db = self._get_db()
        if db is None:
            return None
        with db:
            sess = db.execute(
                select(conversation_session_table).where(
                    conversation_session_table.c.scoped_thread_id == scoped_thread_id
                )
            ).mappings().first()
            if not sess:
                return None
            msgs = db.execute(
                select(message_table)
                .where(message_table.c.session_id == sess["id"])
                .order_by(message_table.c.seq.asc())
            ).mappings().all()
            metas = db.execute(
                select(message_metadata_table)
                .where(message_metadata_table.c.session_id == sess["id"])
                .order_by(message_metadata_table.c.created_at.asc())
            ).mappings().all()
            meta_by_msg = {m["message_id"]: dict(m) for m in metas}
            msg_list = []
            for m in msgs:
                item = dict(m)
                md = meta_by_msg.get(m["id"])
                if md:
                    md["latency_ms"] = float(md.get("latency_ms") or 0.0)
                    md["estimated_cost_usd"] = float(md.get("estimated_cost_usd") or 0.0)
                item["metadata"] = md
                msg_list.append(item)
            return {"session": _session_dict(sess), "messages": msg_list}

    def _get_metrics_sync(self, user_id: str | None = None) -> dict[str, Any]:
        db = self._get_db()
        if db is None:
            return {
                "executions": 0,
                "sessions": 0,
                "avg_input_tokens_per_request": 0.0,
                "avg_output_tokens_per_request": 0.0,
                "total_cached_input_tokens": 0,
                "tokens_per_agent_execution": 0.0,
                "tokens_per_tool_call": 0.0,
                "tokens_per_successful_task": 0.0,
                "avg_agent_iterations": 0.0,
                "cost_per_completed_workflow_usd": 0.0,
                "task_success_rate": 0.0,
            }
        with db:
            meta_stmt = select(message_metadata_table)
            sess_stmt = select(conversation_session_table)
            if user_id:
                user_session_ids = select(conversation_session_table.c.id).where(
                    conversation_session_table.c.user_id == user_id
                )
                meta_stmt = meta_stmt.where(message_metadata_table.c.session_id.in_(user_session_ids))
                sess_stmt = sess_stmt.where(conversation_session_table.c.user_id == user_id)

            metas = db.execute(meta_stmt).mappings().all()
            sessions = db.execute(sess_stmt).mappings().all()

        exec_count = len(metas)
        if exec_count == 0:
            return {
                "executions": 0,
                "sessions": len(sessions),
                "avg_input_tokens_per_request": 0.0,
                "avg_output_tokens_per_request": 0.0,
                "total_cached_input_tokens": 0,
                "tokens_per_agent_execution": 0.0,
                "tokens_per_tool_call": 0.0,
                "tokens_per_successful_task": 0.0,
                "avg_agent_iterations": 0.0,
                "cost_per_completed_workflow_usd": 0.0,
                "task_success_rate": 0.0,
            }

        tot_in = sum(int(m["input_tokens"] or 0) for m in metas)
        tot_out = sum(int(m["output_tokens"] or 0) for m in metas)
        tot_cached = sum(int(m["cached_input_tokens"] or 0) for m in metas)
        tot_tokens = sum(int(m["total_tokens"] or 0) for m in metas)
        tot_tools = sum(int(m["tool_call_count"] or 0) for m in metas)
        tot_iters = sum(int(m["agent_iterations"] or 0) for m in metas)
        tot_cost = sum(float(m["estimated_cost_usd"] or 0.0) for m in metas)
        success_metas = [m for m in metas if bool(m["task_succeeded"])]
        success_count = len(success_metas)
        success_tokens = sum(int(m["total_tokens"] or 0) for m in success_metas)
        completed_sessions = [s for s in sessions if s["status"] in {"completed", "awaiting_confirmation", "archived"}] or sessions

        return {
            "executions": exec_count,
            "sessions": len(sessions),
            "avg_input_tokens_per_request": round(tot_in / exec_count, 2),
            "avg_output_tokens_per_request": round(tot_out / exec_count, 2),
            "total_cached_input_tokens": tot_cached,
            "tokens_per_agent_execution": round(tot_tokens / exec_count, 2),
            "tokens_per_tool_call": round(tot_tokens / tot_tools, 2) if tot_tools else 0.0,
            "tokens_per_successful_task": round(success_tokens / success_count, 2) if success_count else 0.0,
            "avg_agent_iterations": round(tot_iters / exec_count, 2),
            "cost_per_completed_workflow_usd": round(tot_cost / max(1, len(completed_sessions)), 6),
            "task_success_rate": round(success_count / exec_count, 4),
        }

    async def ensure_session(self, **kwargs: Any) -> dict[str, Any] | None:
        set_request_stage("db.conversation_session.ensure")
        try:
            return await anyio.to_thread.run_sync(lambda: self._ensure_session_sync(**kwargs))
        except Exception as exc:
            logger.warning("ConversationStore ensure_session failed: %s: %s", type(exc).__name__, exc)
            return None

    async def record_turn(self, **kwargs: Any) -> dict[str, Any] | None:
        set_request_stage("db.message.record_turn")
        try:
            return await anyio.to_thread.run_sync(lambda: self._record_turn_sync(**kwargs))
        except Exception as exc:
            logger.warning("ConversationStore record_turn failed: %s: %s", type(exc).__name__, exc)
            return None

    async def get_unsummarized_messages(self, session_id: str) -> list[dict[str, Any]]:
        try:
            return await anyio.to_thread.run_sync(self._get_unsummarized_messages_sync, session_id)
        except Exception as exc:
            logger.warning("ConversationStore get_unsummarized_messages failed: %s", exc)
            return []

    async def apply_summary(self, **kwargs: Any) -> None:
        set_request_stage("db.conversation_session.summarize")
        try:
            await anyio.to_thread.run_sync(lambda: self._apply_summary_sync(**kwargs))
        except Exception as exc:
            logger.warning("ConversationStore apply_summary failed: %s", exc)

    async def list_sessions(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return await anyio.to_thread.run_sync(self._list_sessions_sync, user_id, limit)

    async def get_session_with_messages(self, scoped_thread_id: str) -> dict[str, Any] | None:
        return await anyio.to_thread.run_sync(self._get_session_with_messages_sync, scoped_thread_id)

    async def get_metrics(self, user_id: str | None = None) -> dict[str, Any]:
        return await anyio.to_thread.run_sync(self._get_metrics_sync, user_id)
