import asyncio
import json
import os
from typing import Any

import anyio
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
import logfire
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text

from config.database import SessionLocal
from config.logging_setup import get_logger, set_request_stage
from config.settings import settings
from features.agent.schemas import PendingAction

logger = get_logger("checkpointer")


class CheckpointManager:
    """Manages PostgreSQL LangGraph checkpointing with safe InMemory fallback."""

    def __init__(self) -> None:
        self._pool: AsyncConnectionPool | None = None
        self._pool_loop: asyncio.AbstractEventLoop | None = None
        self._started_loop: asyncio.AbstractEventLoop | None = None
        self._retry_after: float = 0.0
        self._checkpointer: BaseCheckpointSaver = InMemorySaver()
        self._using_postgres = False

    @property
    def checkpointer(self) -> BaseCheckpointSaver:
        return self._checkpointer

    @property
    def using_postgres(self) -> bool:
        return self._using_postgres

    @property
    def is_loop_ready(self) -> bool:
        try:
            loop = asyncio.get_running_loop()
            if self._pool is not None and self._pool_loop is loop:
                return True
            if self._started_loop is loop:
                return not self._retry_after or loop.time() < self._retry_after
            return False
        except RuntimeError:
            return False

    async def startup(self) -> BaseCheckpointSaver:
        current_loop = asyncio.get_running_loop()
        if self._pool is not None and self._pool_loop is current_loop:
            return self._checkpointer
        if self._pool is not None and self._pool_loop is not current_loop:
            self._pool = None
            self._pool_loop = None
            self._using_postgres = False
        conninfo = settings.psycopg_database_url
        if not conninfo or not conninfo.startswith("postgresql://"):
            logfire.warn("bow.checkpointer.inmemory_fallback", reason="missing_postgres_url")
            self._checkpointer = InMemorySaver()
            self._using_postgres = False
            self._started_loop = current_loop
            self._retry_after = 0.0
            return self._checkpointer

        try:
            logger.debug("Opening PostgreSQL AsyncConnectionPool for LangGraph checkpointer...")
            is_vercel = os.getenv("VERCEL") == "1"
            pool = AsyncConnectionPool(
                conninfo=conninfo,
                min_size=0 if is_vercel else 1,
                max_size=2 if is_vercel else 10,
                timeout=5.0,
                open=False,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "connect_timeout": 5},
            )
            await pool.open()
            saver = AsyncPostgresSaver(pool)
            await saver.setup()
            self._pool = pool
            self._pool_loop = current_loop
            self._started_loop = current_loop
            self._retry_after = 0.0
            self._checkpointer = saver
            self._using_postgres = True
            logger.info("PostgreSQL LangGraph checkpointer ready")
            logfire.info("bow.checkpointer.postgres_ready")
        except Exception as exc:
            logger.warning(
                "PostgreSQL checkpointer unavailable (%s: %s); falling back to InMemorySaver",
                type(exc).__name__,
                exc,
            )
            logfire.warn(
                "bow.checkpointer.postgres_unavailable",
                error_type=type(exc).__name__,
            )
            self._checkpointer = InMemorySaver()
            self._using_postgres = False
            self._started_loop = current_loop
            self._retry_after = current_loop.time() + 15.0
        return self._checkpointer

    async def shutdown(self) -> None:
        if self._pool is not None:
            if self._pool_loop is asyncio.get_running_loop():
                await self._pool.close()
            self._pool = None
            self._pool_loop = None
            self._using_postgres = False


class PendingActionStore:
    """PostgreSQL-backed store for HITL pending actions and thread metadata."""

    @staticmethod
    def _save_sync(
        scoped_thread_id: str,
        user_id: str,
        thread_id: str,
        pending: PendingAction,
        last_status: str,
        last_model: str,
    ) -> None:
        if SessionLocal is None:
            return
        with SessionLocal() as db:
            db.execute(
                text(
                    """
                    INSERT INTO agent_pending_actions (
                        scoped_thread_id, user_id, thread_id, action_id, tool_name,
                        summary, arguments, last_status, last_model, updated_at
                    ) VALUES (
                        :scoped_thread_id, :user_id, :thread_id, :action_id, :tool_name,
                        :summary, CAST(:arguments AS JSON), :last_status, :last_model, now()
                    )
                    ON CONFLICT (scoped_thread_id) DO UPDATE SET
                        action_id = EXCLUDED.action_id,
                        tool_name = EXCLUDED.tool_name,
                        summary = EXCLUDED.summary,
                        arguments = EXCLUDED.arguments,
                        last_status = EXCLUDED.last_status,
                        last_model = EXCLUDED.last_model,
                        updated_at = now()
                    """
                ),
                {
                    "scoped_thread_id": scoped_thread_id,
                    "user_id": user_id,
                    "thread_id": thread_id,
                    "action_id": pending.action_id,
                    "tool_name": pending.tool_name,
                    "summary": pending.summary,
                    "arguments": json.dumps(pending.arguments),
                    "last_status": last_status,
                    "last_model": last_model,
                },
            )
            db.commit()

    @staticmethod
    def _get_sync(scoped_thread_id: str) -> dict[str, Any] | None:
        if SessionLocal is None:
            return None
        with SessionLocal() as db:
            row = db.execute(
                text(
                    """
                    SELECT action_id, tool_name, summary, arguments, last_status, last_model
                    FROM agent_pending_actions
                    WHERE scoped_thread_id = :scoped_thread_id
                    """
                ),
                {"scoped_thread_id": scoped_thread_id},
            ).mappings().first()
            if not row:
                return None
            return dict(row)

    @staticmethod
    def _delete_sync(scoped_thread_id: str) -> None:
        if SessionLocal is None:
            return
        with SessionLocal() as db:
            db.execute(
                text("DELETE FROM agent_pending_actions WHERE scoped_thread_id = :scoped_thread_id"),
                {"scoped_thread_id": scoped_thread_id},
            )
            db.commit()

    async def save(
        self,
        scoped_thread_id: str,
        user_id: str,
        thread_id: str,
        pending: PendingAction,
        last_status: str,
        last_model: str,
    ) -> None:
        set_request_stage("db.pending_action.save")
        logger.debug("Saving pending action action_id=%s tool=%s thread=%s", pending.action_id, pending.tool_name, thread_id)
        await anyio.to_thread.run_sync(
            self._save_sync,
            scoped_thread_id,
            user_id,
            thread_id,
            pending,
            last_status,
            last_model,
        )

    async def get(self, scoped_thread_id: str) -> PendingAction | None:
        set_request_stage("db.pending_action.get")
        row = await anyio.to_thread.run_sync(self._get_sync, scoped_thread_id)
        if not row:
            return None
        args = row["arguments"] if isinstance(row["arguments"], dict) else json.loads(row["arguments"] or "{}")
        return PendingAction(
            action_id=row["action_id"],
            tool_name=row["tool_name"],
            summary=row["summary"],
            arguments=args,
        )

    async def delete(self, scoped_thread_id: str) -> None:
        set_request_stage("db.pending_action.delete")
        logger.debug("Deleting pending action for scoped_thread=%s", scoped_thread_id)
        await anyio.to_thread.run_sync(self._delete_sync, scoped_thread_id)
