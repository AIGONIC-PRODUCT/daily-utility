import asyncio
import base64
import binascii
import re
import time
from typing import Any, Literal
from urllib.parse import quote

import anyio
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
import logfire

from config.logging_setup import get_logger, set_request_stage
from features.auth import AuthenticatedPrincipal, require_authenticated_principal
from features.backend_proxy import backend_request
from features.catalog import query_services_and_professionals_sync

logger = get_logger("bookings.tools")
_OTP_4_DIGIT_RE = re.compile(r"^\d{4}$")


def _require_role(principal: AuthenticatedPrincipal, allowed: frozenset[str], tool_name: str) -> None:
    if principal.role not in allowed:
        raise ToolError(f"Tool '{tool_name}' is restricted to roles {sorted(allowed)}, not '{principal.role}'")


def _safe_id(value: str, label: str = "booking_id") -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ToolError(f"{label} is required")
    return quote(cleaned, safe="")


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
            data = await backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}", principal)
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
            data = await backend_request("PATCH", f"/api/bookings/{_safe_id(booking_id)}", principal, json_body=body)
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
                f"/api/bookings/{_safe_id(booking_id)}/cancel",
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

    # --- Worker Lifecycle Tools ---

    @mcp.tool()
    async def get_my_jobs(status_filter: str | None = None) -> dict[str, Any]:
        """List pending job offers and assigned jobs for the authenticated worker."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "get_my_jobs")
        set_request_stage("tool:get_my_jobs")
        logger.debug("Tool get_my_jobs start user=%s status_filter=%s", principal.user_id, status_filter)
        with logfire.span("mcp.tool.get_my_jobs", user_id=principal.user_id):
            dash = await backend_request("GET", "/api/worker/dashboard", principal)
            jobs = dash.get("jobs") or []
            if status_filter:
                target = status_filter.strip().casefold()
                jobs = [j for j in jobs if str(j.get("status", "")).casefold() == target]
            logfire.info(
                "mcp.tool.completed",
                tool="get_my_jobs",
                user_id=principal.user_id,
                count=len(jobs),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return {
                "verification_status": dash.get("verification_status"),
                "is_available": bool(dash.get("is_available")),
                "counts": dash.get("counts") or {},
                "earnings_completed": dash.get("earnings_completed", 0),
                "earnings_summary": dash.get("earnings_summary") or {},
                "average_rating": dash.get("average_rating"),
                "review_count": dash.get("review_count", 0),
                "jobs": jobs,
            }

    @mcp.tool()
    async def accept_job(booking_id: str) -> dict[str, Any]:
        """Accept an available job offer or assigned booking for the authenticated worker."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "accept_job")
        set_request_stage("tool:accept_job")
        logger.debug("Tool accept_job start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.accept_job", user_id=principal.user_id):
            data = await backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/accept", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="accept_job",
                user_id=principal.user_id,
                booking_code=data.get("code"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def reject_job(booking_id: str) -> dict[str, Any]:
        """Decline an available job offer or newly assigned booking for the authenticated worker."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "reject_job")
        set_request_stage("tool:reject_job")
        logger.debug("Tool reject_job start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.reject_job", user_id=principal.user_id):
            data = await backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/reject", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="reject_job",
                user_id=principal.user_id,
                booking_code=data.get("code"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def update_job_status(
        booking_id: str,
        status: Literal["on_the_way", "arrived", "in_progress", "completed", "closed"],
        otp: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Advance an assigned job's status, enforcing the backend's transition and 4-digit OTP rules."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "update_job_status")
        set_request_stage(f"tool:update_job_status:{status}")
        cleaned_otp = otp.strip() if otp is not None and otp.strip() else None
        if cleaned_otp is not None and not _OTP_4_DIGIT_RE.match(cleaned_otp):
            raise ToolError("OTP must be a 4-digit numeric code")

        logger.debug(
            "Tool update_job_status start user=%s booking_id=%s status=%s has_otp=%s",
            principal.user_id,
            booking_id,
            status,
            cleaned_otp is not None,
        )
        safe_bid = _safe_id(booking_id)
        with logfire.span("mcp.tool.update_job_status", user_id=principal.user_id, target_status=status):
            if status == "completed" and cleaned_otp is not None:
                data = await backend_request(
                    "POST",
                    f"/api/bookings/{safe_bid}/verify-otp",
                    principal,
                    json_body={"otp": cleaned_otp, "kind": "completion"},
                )
            else:
                body: dict[str, Any] = {"status": status, "note": note}
                if cleaned_otp is not None:
                    body["otp"] = cleaned_otp
                data = await backend_request(
                    "PATCH",
                    f"/api/bookings/{safe_bid}/status",
                    principal,
                    json_body=body,
                )
            logfire.info(
                "mcp.tool.completed",
                tool="update_job_status",
                user_id=principal.user_id,
                booking_code=data.get("code"),
                status=data.get("status"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    # --- Payment, Invoice, Review & Messaging Tools ---

    @mcp.tool()
    async def get_payment_status(booking_id: str) -> dict[str, Any]:
        """Check payment and invoice generation status for a booking."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer", "worker", "agency"}), "get_payment_status")
        set_request_stage("tool:get_payment_status")
        logger.debug("Tool get_payment_status start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.get_payment_status", user_id=principal.user_id):
            data = await backend_request("GET", f"/api/payments/{_safe_id(booking_id)}", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="get_payment_status",
                user_id=principal.user_id,
                payment_status=data.get("payment_status"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def get_invoice(booking_id: str) -> dict[str, Any]:
        """Retrieve the final invoice for a paid booking."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer", "worker", "agency"}), "get_invoice")
        set_request_stage("tool:get_invoice")
        logger.debug("Tool get_invoice start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.get_invoice", user_id=principal.user_id):
            data = await backend_request("GET", f"/api/invoices/{_safe_id(booking_id)}", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="get_invoice",
                user_id=principal.user_id,
                invoice_number=data.get("invoice_number"),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def review_worker(booking_id: str, rating: int, comment: str = "") -> dict[str, Any]:
        """Submit a 1-5 rating and optional review comment on a completed booking."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer"}), "review_worker")
        if not isinstance(rating, int) or rating < 1 or rating > 5:
            raise ToolError("Rating must be an integer between 1 and 5")
        set_request_stage("tool:review_worker")
        logger.debug("Tool review_worker start user=%s booking_id=%s rating=%s", principal.user_id, booking_id, rating)
        with logfire.span("mcp.tool.review_worker", user_id=principal.user_id):
            data = await backend_request(
                "POST",
                f"/api/bookings/{_safe_id(booking_id)}/review",
                principal,
                json_body={"rating": rating, "comment": comment.strip()},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="review_worker",
                user_id=principal.user_id,
                rating=rating,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def get_booking_messages(booking_id: str) -> list[dict[str, Any]]:
        """Read booking chat messages between the customer and assigned worker."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer", "worker", "agency"}), "get_booking_messages")
        set_request_stage("tool:get_booking_messages")
        logger.debug("Tool get_booking_messages start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.get_booking_messages", user_id=principal.user_id):
            data = await backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}/messages", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="get_booking_messages",
                user_id=principal.user_id,
                count=len(data) if isinstance(data, list) else 0,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def send_booking_message(booking_id: str, message: str) -> dict[str, Any]:
        """Send a chat message on an accepted/active booking between customer and worker."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer", "worker", "agency"}), "send_booking_message")
        cleaned = str(message or "").strip()
        if not cleaned:
            raise ToolError("Message text cannot be empty")
        set_request_stage("tool:send_booking_message")
        logger.debug("Tool send_booking_message start user=%s booking_id=%s", principal.user_id, booking_id)
        with logfire.span("mcp.tool.send_booking_message", user_id=principal.user_id):
            data = await backend_request(
                "POST",
                f"/api/bookings/{_safe_id(booking_id)}/messages",
                principal,
                json_body={"message": cleaned[:1500]},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="send_booking_message",
                user_id=principal.user_id,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    # --- Phase 2: Full Customer & Worker Lifecycle Tools ---

    @mcp.tool()
    async def get_booking_status(booking_id: str) -> dict[str, Any]:
        """Show booking status, assigned worker, schedule, OTP verification flags, and recommended next step."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer", "worker", "agency"}), "get_booking_status")
        set_request_stage("tool:get_booking_status")
        with logfire.span("mcp.tool.get_booking_status", user_id=principal.user_id):
            data = await backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}", principal)
            st = str(data.get("status") or "")
            arr_ok = bool(data.get("booking_otp_verified"))
            comp_ok = bool(data.get("completion_otp_verified"))
            pay_st = str(data.get("payment_status") or "unpaid")
            next_step_map = {
                "pending": "Waiting for an approved worker or agency assignment.",
                "assigned": "Worker is assigned and needs to accept or decline the request.",
                "accepted": "Worker will mark 'on the way' before travelling.",
                "on_the_way": "Worker is travelling to the service address; track location or mark arrived.",
                "arrived": "Share the 4-digit Arrival OTP to begin the service." if not arr_ok else "Service ready to move in progress.",
                "in_progress": "Service is underway; resolve any extra charges and verify Completion OTP to finish.",
                "completed": "Service completed; finalize platform fee/payment and invoice." if pay_st != "paid" else "Payment complete; invoice ready and customer can review.",
                "closed": "Booking is closed.",
                "cancelled": "Booking was cancelled.",
            }
            out = {
                "id": data.get("id"),
                "code": data.get("code"),
                "service": data.get("service"),
                "status": st,
                "scheduled_at": data.get("date"),
                "worker": data.get("worker"),
                "worker_id": data.get("worker_id"),
                "booking_otp_verified": arr_ok,
                "completion_otp_verified": comp_ok,
                "payment_status": pay_st,
                "invoice_status": data.get("invoice_status"),
                "next_step": next_step_map.get(st, "Check booking details."),
            }
            logfire.info(
                "mcp.tool.completed",
                tool="get_booking_status",
                user_id=principal.user_id,
                booking_code=out.get("code"),
                status=st,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return out

    @mcp.tool()
    async def reschedule_booking(
        booking_id: str,
        scheduled_at: str,
        reason: str = "Customer requested reschedule",
    ) -> dict[str, Any]:
        """Request a new date/time for an eligible pending or assigned customer booking."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer"}), "reschedule_booking")
        set_request_stage("tool:reschedule_booking")
        cleaned_reason = (reason or "Customer requested reschedule").strip()
        if len(cleaned_reason) < 3:
            cleaned_reason = "Customer requested reschedule"
        with logfire.span("mcp.tool.reschedule_booking", user_id=principal.user_id):
            data = await backend_request(
                "PATCH",
                f"/api/bookings/{_safe_id(booking_id)}/reschedule",
                principal,
                json_body={"scheduled_at": scheduled_at, "reason": cleaned_reason[:500]},
            )
            booking = data.get("booking") if isinstance(data, dict) and "booking" in data else data
            logfire.info(
                "mcp.tool.completed",
                tool="reschedule_booking",
                user_id=principal.user_id,
                booking_code=booking.get("code") if isinstance(booking, dict) else None,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def set_worker_availability(is_available: bool) -> dict[str, Any]:
        """Set the authenticated worker online (True) or offline (False) to receive job offers."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "set_worker_availability")
        set_request_stage("tool:set_worker_availability")
        with logfire.span("mcp.tool.set_worker_availability", user_id=principal.user_id, is_available=is_available):
            data = await backend_request(
                "PATCH",
                "/api/worker/availability",
                principal,
                json_body={"is_available": bool(is_available)},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="set_worker_availability",
                user_id=principal.user_id,
                is_available=bool(data.get("is_available")) if isinstance(data, dict) else bool(is_available),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def get_worker_location(booking_id: str) -> dict[str, Any]:
        """Show the assigned worker's live coordinates and arrival progress for an active booking."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer", "worker", "agency"}), "get_worker_location")
        set_request_stage("tool:get_worker_location")
        with logfire.span("mcp.tool.get_worker_location", user_id=principal.user_id):
            data = await backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}/location", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="get_worker_location",
                user_id=principal.user_id,
                has_location=bool(isinstance(data, dict) and (data.get("latitude") is not None or data.get("location"))),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def request_additional_charge(
        booking_id: str,
        description: str,
        items: list[dict[str, Any]] | None = None,
        labour_amount: float = 0.0,
    ) -> dict[str, Any]:
        """Send an itemized additional materials/labour charge request on an in-progress booking."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "request_additional_charge")
        set_request_stage("tool:request_additional_charge")
        cleaned_desc = str(description or "").strip()
        if len(cleaned_desc) < 3:
            raise ToolError("Charge description must be at least 3 characters")
        with logfire.span("mcp.tool.request_additional_charge", user_id=principal.user_id):
            data = await backend_request(
                "POST",
                f"/api/bookings/{_safe_id(booking_id)}/charges",
                principal,
                json_body={
                    "description": cleaned_desc[:2000],
                    "items": items or [],
                    "labour_amount": float(labour_amount or 0.0),
                },
            )
            logfire.info(
                "mcp.tool.completed",
                tool="request_additional_charge",
                user_id=principal.user_id,
                charge_id=data.get("id") if isinstance(data, dict) else None,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def decide_additional_charge(
        charge_id: str,
        decision: Literal["approved", "rejected"],
        note: str = "",
    ) -> dict[str, Any]:
        """Approve or reject a worker's pending extra-charge request as the customer."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer"}), "decide_additional_charge")
        set_request_stage("tool:decide_additional_charge")
        with logfire.span("mcp.tool.decide_additional_charge", user_id=principal.user_id, decision=decision):
            data = await backend_request(
                "PATCH",
                f"/api/charges/{_safe_id(charge_id, label='charge_id')}/decision",
                principal,
                json_body={"decision": decision, "note": str(note or "").strip()[:1000]},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="decide_additional_charge",
                user_id=principal.user_id,
                decision=decision,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def add_work_photo(
        booking_id: str,
        phase: Literal["before", "after"],
        image_base64: str,
        caption: str = "",
        materials_used: str = "",
        filename: str = "work-photo.jpg",
        mime_type: str = "image/jpeg",
    ) -> dict[str, Any]:
        """Upload a before or after work photo (base64 JPG/PNG/WebP) as multipart/form-data to Backend."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "add_work_photo")
        if phase not in {"before", "after"}:
            raise ToolError("Phase must be 'before' or 'after'")

        raw_b64 = str(image_base64 or "").strip()
        resolved_mime = str(mime_type or "image/jpeg").strip().lower()
        if raw_b64.startswith("data:") and ";base64," in raw_b64:
            header, raw_b64 = raw_b64.split(";base64,", 1)
            extracted_mime = header[5:].strip().lower()
            if extracted_mime:
                resolved_mime = extracted_mime
        if not raw_b64:
            raise ToolError("image_base64 is required")

        try:
            content = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ToolError("Invalid base64 image payload") from exc
        if not content:
            raise ToolError("Decoded image payload is empty")

        safe_name = filename.strip() or "work-photo.jpg"
        if resolved_mime == "image/png" and not safe_name.lower().endswith(".png"):
            safe_name = "work-photo.png"
        elif resolved_mime == "image/webp" and not safe_name.lower().endswith(".webp"):
            safe_name = "work-photo.webp"

        set_request_stage("tool:add_work_photo")
        with logfire.span("mcp.tool.add_work_photo", user_id=principal.user_id, phase=phase):
            data = await backend_request(
                "POST",
                f"/api/bookings/{_safe_id(booking_id)}/work-photos",
                principal,
                form_data={
                    "phase": phase,
                    "caption": str(caption or "").strip()[:500],
                    "materials_used": str(materials_used or "").strip()[:500],
                },
                files={"file": (safe_name, content, resolved_mime)},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="add_work_photo",
                user_id=principal.user_id,
                phase=phase,
                photo_id=data.get("id") if isinstance(data, dict) else None,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def get_work_photos(booking_id: str) -> list[dict[str, Any]]:
        """View uploaded before and after work photos for a booking."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"customer", "worker", "agency"}), "get_work_photos")
        set_request_stage("tool:get_work_photos")
        with logfire.span("mcp.tool.get_work_photos", user_id=principal.user_id):
            data = await backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}/work-photos", principal)
            logfire.info(
                "mcp.tool.completed",
                tool="get_work_photos",
                user_id=principal.user_id,
                count=len(data) if isinstance(data, list) else 0,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def complete_job(booking_id: str, otp: str) -> dict[str, Any]:
        """Complete an in-progress job using the customer's required 4-digit Completion OTP."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "complete_job")
        cleaned_otp = str(otp or "").strip()
        if not _OTP_4_DIGIT_RE.match(cleaned_otp):
            raise ToolError("Completion OTP must be a 4-digit numeric code")
        set_request_stage("tool:complete_job")
        with logfire.span("mcp.tool.complete_job", user_id=principal.user_id):
            data = await backend_request(
                "POST",
                f"/api/bookings/{_safe_id(booking_id)}/verify-otp",
                principal,
                json_body={"otp": cleaned_otp, "kind": "completion"},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="complete_job",
                user_id=principal.user_id,
                booking_code=data.get("code") if isinstance(data, dict) else None,
                status=data.get("status") if isinstance(data, dict) else None,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data

    @mcp.tool()
    async def get_earnings_summary(period: Literal["today", "week", "month"] = "today") -> dict[str, Any]:
        """Retrieve verified earnings breakdown and payout history for the authenticated worker."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        _require_role(principal, frozenset({"worker"}), "get_earnings_summary")
        safe_period = period if period in {"today", "week", "month"} else "today"
        set_request_stage("tool:get_earnings_summary")
        with logfire.span("mcp.tool.get_earnings_summary", user_id=principal.user_id, period=safe_period):
            data = await backend_request(
                "GET",
                "/api/worker/payouts",
                principal,
                params={"period": safe_period},
            )
            logfire.info(
                "mcp.tool.completed",
                tool="get_earnings_summary",
                user_id=principal.user_id,
                period=safe_period,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return data
