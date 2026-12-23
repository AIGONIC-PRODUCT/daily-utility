import asyncio
import time
from typing import Any

import anyio
import logfire
from fastmcp import FastMCP

from config.logging_setup import get_logger, set_request_stage
from features.auth import require_authenticated_principal
from features.backend_proxy import backend_request
from features.catalog import query_services_and_professionals_sync

logger = get_logger("bookings.tools")


def register_booking_tools(mcp: FastMCP) -> None:
    """Register booking, address, and voice-planning tools."""

    @mcp.tool()
    async def get_user_addresses() -> list[dict[str, Any]]:
        """List saved addresses for the authenticated customer."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:get_user_addresses")
        logger.debug("Tool get_user_addresses start user=%s", principal.user_id)
        with logfire.span("mcp.tool.get_user_addresses", user_id=principal.user_id):
            data = await backend_request("GET", "/api/addresses", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="get_user_addresses",
                user_id=principal.user_id,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def plan_booking_context(
        query: str,
        location: str | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        """Fetch matching services, approved professionals, and saved addresses concurrently."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:plan_booking_context")
        logger.debug("Tool plan_booking_context start user=%s query=%r", principal.user_id, query)
        with logfire.span("mcp.tool.plan_booking_context", user_id=principal.user_id):
            catalog_task = anyio.to_thread.run_sync(
                query_services_and_professionals_sync, query, None, location, limit
            )
            if principal.role == "customer":
                addr_task = backend_request("GET", "/api/addresses", principal)
                catalog, addresses = await asyncio.gather(catalog_task, addr_task)
            else:
                catalog = await catalog_task
                addresses = []
            logfire.info(
                "mcp.tool.completed",
                tool="plan_booking_context",
                user_id=principal.user_id,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return {
                "services": catalog["services"],
                "professionals": catalog["professionals"],
                "saved_addresses": addresses,
            }

    @mcp.tool()
    async def list_my_bookings(status_filter: str | None = None) -> list[dict[str, Any]]:
        """List bookings belonging to the authenticated user (and organization)."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:list_my_bookings")
        logger.debug("Tool list_my_bookings start user=%s status_filter=%s", principal.user_id, status_filter)
        with logfire.span("mcp.tool.list_my_bookings", user_id=principal.user_id):
            bookings = await backend_request("GET", "/api/bookings", principal)
            if status_filter:
                target = status_filter.strip().casefold()
                bookings = [b for b in bookings if str(b.get("status", "")).casefold() == target]
            logfire.info(
                "mcp.tool.completed",
                tool="list_my_bookings",
                user_id=principal.user_id,
                count=len(bookings),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return bookings

    @mcp.tool()
    async def get_booking_details(booking_id: str) -> dict[str, Any]:
        """Get details for a booking accessible to the authenticated user."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:get_booking_details")
        logger.debug("Tool get_booking_details start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.get_booking_details", user_id=principal.user_id):
            data = await backend_request("GET", f"/api/bookings/{booking_id}", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="get_booking_details",
                user_id=principal.user_id,
                booking_code=data.get("code"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def create_booking(
        service_id: int,
        scheduled_at: str,
        address: str,
        instructions: str = "",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a booking for the authenticated customer via Backend API."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:create_booking")
        logger.debug("Tool create_booking start user=%s service_id=%s", principal.user_id, service_id)
        with logfire.span("mcp.tool.create_booking", user_id=principal.user_id):
            data = await backend_request(
                "POST",
                "/api/bookings",
                principal,
                json_body={
                    "service_id": service_id,
                    "scheduled_at": scheduled_at,
                    "address": address,
                    "instructions": instructions,
                },
                idempotency_key=idempotency_key,
            )
            logfire.info(
                "mcp.tool.completed",
                tool="create_booking",
                user_id=principal.user_id,
                booking_code=data.get("code"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def update_booking(
        booking_id: str,
        scheduled_at: str | None = None,
        address: str | None = None,
        instructions: str | None = None,
    ) -> dict[str, Any]:
        """Update a pending or assigned booking owned by the authenticated customer."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:update_booking")
        logger.debug("Tool update_booking start user=%s booking_id=%s", principal.user_id, booking_id)
        body: dict[str, Any] = {}
        if scheduled_at is not None:
            body["scheduled_at"] = scheduled_at
        if address is not None:
            body["address"] = address
        if instructions is not None:
            body["instructions"] = instructions

        with logfire.span("mcp.tool.update_booking", user_id=principal.user_id):
            data = await backend_request("PATCH", f"/api/bookings/{booking_id}", principal, json_body=body)
            logfire.info(
                "mcp.tool.completed",
                tool="update_booking",
                user_id=principal.user_id,
                booking_code=data.get("code"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def cancel_booking(booking_id: str, reason: str = "") -> dict[str, Any]:
        """Cancel an eligible booking owned by the authenticated user."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:cancel_booking")
        logger.debug("Tool cancel_booking start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.cancel_booking", user_id=principal.user_id):
            data = await backend_request(
                "POST",
                f"/api/bookings/{booking_id}/cancel",
                principal,
                json_body={"reason": reason},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="cancel_booking",
                user_id=principal.user_id,
                booking_code=data.get("code"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data
