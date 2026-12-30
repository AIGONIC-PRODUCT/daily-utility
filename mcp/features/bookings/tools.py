import asyncio
import base64
import binascii
import re
import time
from typing import Any, Awaitable, Callable, Literal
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
_ALL_ROLES = frozenset({"customer", "worker", "agency"})
_WORKER_ONLY = frozenset({"worker"})
_CUSTOMER_ONLY = frozenset({"customer"})
_MAX_PHOTO_B64_CHARS = 14_000_000  # ~10 MB decoded cap before base64 decode

_NEXT_STEP_MAP = {
    "pending": "Waiting for an approved worker or agency assignment.",
    "assigned": "Worker is assigned and needs to accept or decline the request.",
    "accepted": "Worker will mark 'on the way' before travelling.",
    "on_the_way": "Worker is travelling to the service address; track location or mark arrived.",
    "in_progress": "Service is underway; resolve any extra charges and verify Completion OTP to finish.",
    "closed": "Booking is closed.",
    "cancelled": "Booking was cancelled.",
}


def _safe_id(value: str, label: str = "booking_id") -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ToolError(f"{label} is required")
    return quote(cleaned, safe="")


def _validate_otp(otp: str, label: str = "OTP") -> str:
    cleaned = str(otp or "").strip()
    if not _OTP_4_DIGIT_RE.match(cleaned):
        raise ToolError(f"{label} must be a 4-digit numeric code")
    return cleaned


async def _run_tool(
    tool_name: str,
    roles: frozenset[str] | None,
    fn: Callable[[AuthenticatedPrincipal], Awaitable[Any]],
    *,
    stage: str | None = None,
    span_attrs: dict[str, Any] | None = None,
) -> Any:
    started = time.perf_counter()
    principal = require_authenticated_principal()
    if roles is not None and principal.role not in roles:
        raise ToolError(f"Tool '{tool_name}' is restricted to roles {sorted(roles)}, not '{principal.role}'")
    set_request_stage(stage or f"tool:{tool_name}")
    logger.debug("Tool %s start user=%s", tool_name, principal.user_id)
    with logfire.span(f"mcp.tool.{tool_name}", user_id=principal.user_id, **(span_attrs or {})):
        data = await fn(principal)
        logfire.info(
            "mcp.tool.completed",
            tool=tool_name,
            user_id=principal.user_id,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return data


def register_booking_tools(mcp: FastMCP) -> None:
    """Register booking, address, worker, payment, and voice-planning tools."""

    @mcp.tool()
    async def get_user_addresses() -> list[dict[str, Any]]:
        """List saved addresses for the authenticated customer."""
        return await _run_tool("get_user_addresses", None, lambda p: backend_request("GET", "/api/addresses", p))

    @mcp.tool()
    async def plan_booking_context(query: str, location: str | None = None, limit: int = 5) -> dict[str, Any]:
        """Fetch matching services, approved professionals, and saved addresses concurrently."""
        async def _op(p: AuthenticatedPrincipal) -> dict[str, Any]:
            catalog_task = anyio.to_thread.run_sync(query_services_and_professionals_sync, query, None, location, limit)
            if p.role == "customer":
                catalog, addresses = await asyncio.gather(catalog_task, backend_request("GET", "/api/addresses", p))
            else:
                catalog, addresses = await catalog_task, []
            return {"services": catalog["services"], "professionals": catalog["professionals"], "saved_addresses": addresses}

        return await _run_tool("plan_booking_context", None, _op)

    @mcp.tool()
    async def list_my_bookings(status_filter: str | None = None) -> list[dict[str, Any]]:
        """List bookings belonging to the authenticated user (and organization)."""
        async def _op(p: AuthenticatedPrincipal) -> list[dict[str, Any]]:
            bookings = await backend_request("GET", "/api/bookings", p)
            if status_filter:
                target = status_filter.strip().casefold()
                bookings = [b for b in bookings if str(b.get("status", "")).casefold() == target]
            return bookings

        return await _run_tool("list_my_bookings", None, _op)

    @mcp.tool()
    async def get_booking_details(booking_id: str) -> dict[str, Any]:
        """Get details for a booking accessible to the authenticated user."""
        return await _run_tool(
            "get_booking_details", None,
            lambda p: backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}", p),
        )

    @mcp.tool()
    async def create_booking(
        service_id: int,
        scheduled_at: str,
        address: str,
        instructions: str = "",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a booking for the authenticated customer via Backend API."""
        return await _run_tool(
            "create_booking", None,
            lambda p: backend_request(
                "POST", "/api/bookings", p,
                json_body={"service_id": service_id, "scheduled_at": scheduled_at, "address": address, "instructions": instructions},
                idempotency_key=idempotency_key,
            ),
        )

    @mcp.tool()
    async def update_booking(
        booking_id: str,
        scheduled_at: str | None = None,
        address: str | None = None,
        instructions: str | None = None,
    ) -> dict[str, Any]:
        """Update a pending or assigned booking owned by the authenticated customer."""
        body = {k: v for k, v in (("scheduled_at", scheduled_at), ("address", address), ("instructions", instructions)) if v is not None}
        return await _run_tool(
            "update_booking", None,
            lambda p: backend_request("PATCH", f"/api/bookings/{_safe_id(booking_id)}", p, json_body=body),
        )

    @mcp.tool()
    async def cancel_booking(booking_id: str, reason: str = "") -> dict[str, Any]:
        """Cancel an eligible booking owned by the authenticated user."""
        return await _run_tool(
            "cancel_booking", None,
            lambda p: backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/cancel", p, json_body={"reason": reason}),
        )

    # --- Worker Lifecycle Tools ---

    @mcp.tool()
    async def get_my_jobs(status_filter: str | None = None) -> dict[str, Any]:
        """List pending job offers and assigned jobs for the authenticated worker."""
        async def _op(p: AuthenticatedPrincipal) -> dict[str, Any]:
            dash = await backend_request("GET", "/api/worker/dashboard", p)
            jobs = dash.get("jobs") or []
            if status_filter:
                target = status_filter.strip().casefold()
                jobs = [j for j in jobs if str(j.get("status", "")).casefold() == target]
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

        return await _run_tool("get_my_jobs", _WORKER_ONLY, _op)

    @mcp.tool()
    async def accept_job(booking_id: str) -> dict[str, Any]:
        """Accept an available job offer or assigned booking for the authenticated worker."""
        return await _run_tool("accept_job", _WORKER_ONLY, lambda p: backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/accept", p))

    @mcp.tool()
    async def reject_job(booking_id: str) -> dict[str, Any]:
        """Decline an available job offer or newly assigned booking for the authenticated worker."""
        return await _run_tool("reject_job", _WORKER_ONLY, lambda p: backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/reject", p))

    @mcp.tool()
    async def update_job_status(
        booking_id: str,
        status: Literal["on_the_way", "arrived", "in_progress", "completed", "closed"],
        otp: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Advance an assigned job's status, enforcing the backend's transition and 4-digit OTP rules."""
        cleaned_otp = _validate_otp(otp) if otp is not None and otp.strip() else None
        safe_bid = _safe_id(booking_id)

        async def _op(p: AuthenticatedPrincipal) -> dict[str, Any]:
            if status == "completed" and cleaned_otp is not None:
                return await backend_request("POST", f"/api/bookings/{safe_bid}/verify-otp", p, json_body={"otp": cleaned_otp, "kind": "completion"})
            body: dict[str, Any] = {"status": status, "note": note}
            if cleaned_otp is not None:
                body["otp"] = cleaned_otp
            return await backend_request("PATCH", f"/api/bookings/{safe_bid}/status", p, json_body=body)

        return await _run_tool("update_job_status", _WORKER_ONLY, _op, stage=f"tool:update_job_status:{status}", span_attrs={"target_status": status})

    # --- Payment, Invoice, Review & Messaging Tools ---

    @mcp.tool()
    async def get_payment_status(booking_id: str) -> dict[str, Any]:
        """Check payment and invoice generation status for a booking."""
        return await _run_tool("get_payment_status", _ALL_ROLES, lambda p: backend_request("GET", f"/api/payments/{_safe_id(booking_id)}", p))

    @mcp.tool()
    async def get_invoice(booking_id: str) -> dict[str, Any]:
        """Retrieve the final invoice for a paid booking."""
        return await _run_tool("get_invoice", _ALL_ROLES, lambda p: backend_request("GET", f"/api/invoices/{_safe_id(booking_id)}", p))

    @mcp.tool()
    async def review_worker(booking_id: str, rating: int, comment: str = "") -> dict[str, Any]:
        """Submit a 1-5 rating and optional review comment on a completed booking."""
        if not isinstance(rating, int) or rating < 1 or rating > 5:
            raise ToolError("Rating must be an integer between 1 and 5")
        return await _run_tool(
            "review_worker", _CUSTOMER_ONLY,
            lambda p: backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/review", p, json_body={"rating": rating, "comment": comment.strip()}),
        )

    @mcp.tool()
    async def get_booking_messages(booking_id: str) -> list[dict[str, Any]]:
        """Read booking chat messages between the customer and assigned worker."""
        return await _run_tool("get_booking_messages", _ALL_ROLES, lambda p: backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}/messages", p))

    @mcp.tool()
    async def send_booking_message(booking_id: str, message: str) -> dict[str, Any]:
        """Send a chat message on an accepted/active booking between customer and worker."""
        cleaned = str(message or "").strip()
        if not cleaned:
            raise ToolError("Message text cannot be empty")
        return await _run_tool(
            "send_booking_message", _ALL_ROLES,
            lambda p: backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/messages", p, json_body={"message": cleaned[:1500]}),
        )

    # --- Full Customer & Worker Lifecycle Tools ---

    @mcp.tool()
    async def get_booking_status(booking_id: str) -> dict[str, Any]:
        """Show booking status, assigned worker, schedule, OTP verification flags, and recommended next step."""
        async def _op(p: AuthenticatedPrincipal) -> dict[str, Any]:
            data = await backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}", p)
            st = str(data.get("status") or "")
            arr_ok = bool(data.get("booking_otp_verified"))
            pay_st = str(data.get("payment_status") or "unpaid")
            next_step = _NEXT_STEP_MAP.get(st, "Check booking details.")
            if st == "arrived":
                next_step = "Share the 4-digit Arrival OTP to begin the service." if not arr_ok else "Service ready to move in progress."
            elif st == "completed":
                next_step = "Service completed; finalize platform fee/payment and invoice." if pay_st != "paid" else "Payment complete; invoice ready and customer can review."
            return {
                "id": data.get("id"), "code": data.get("code"), "service": data.get("service"),
                "status": st, "scheduled_at": data.get("date"), "worker": data.get("worker"),
                "worker_id": data.get("worker_id"), "booking_otp_verified": arr_ok,
                "completion_otp_verified": bool(data.get("completion_otp_verified")),
                "payment_status": pay_st, "invoice_status": data.get("invoice_status"),
                "next_step": next_step,
            }

        return await _run_tool("get_booking_status", _ALL_ROLES, _op)

    @mcp.tool()
    async def reschedule_booking(
        booking_id: str,
        scheduled_at: str,
        reason: str = "Customer requested reschedule",
    ) -> dict[str, Any]:
        """Request a new date/time for an eligible pending or assigned customer booking."""
        cleaned_reason = (reason or "Customer requested reschedule").strip()
        if len(cleaned_reason) < 3:
            cleaned_reason = "Customer requested reschedule"
        return await _run_tool(
            "reschedule_booking", _CUSTOMER_ONLY,
            lambda p: backend_request("PATCH", f"/api/bookings/{_safe_id(booking_id)}/reschedule", p, json_body={"scheduled_at": scheduled_at, "reason": cleaned_reason[:500]}),
        )

    @mcp.tool()
    async def set_worker_availability(is_available: bool) -> dict[str, Any]:
        """Set the authenticated worker online (True) or offline (False) to receive job offers."""
        return await _run_tool(
            "set_worker_availability", _WORKER_ONLY,
            lambda p: backend_request("PATCH", "/api/worker/availability", p, json_body={"is_available": bool(is_available)}),
            span_attrs={"is_available": is_available},
        )

    @mcp.tool()
    async def get_worker_location(booking_id: str) -> dict[str, Any]:
        """Show the assigned worker's live coordinates and arrival progress for an active booking."""
        return await _run_tool("get_worker_location", _ALL_ROLES, lambda p: backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}/location", p))

    @mcp.tool()
    async def request_additional_charge(
        booking_id: str,
        description: str,
        items: list[dict[str, Any]] | None = None,
        labour_amount: float = 0.0,
    ) -> dict[str, Any]:
        """Send an itemized additional materials/labour charge request on an in-progress booking."""
        cleaned_desc = str(description or "").strip()
        if len(cleaned_desc) < 3:
            raise ToolError("Charge description must be at least 3 characters")
        return await _run_tool(
            "request_additional_charge", _WORKER_ONLY,
            lambda p: backend_request(
                "POST", f"/api/bookings/{_safe_id(booking_id)}/charges", p,
                json_body={"description": cleaned_desc[:2000], "items": items or [], "labour_amount": float(labour_amount or 0.0)},
            ),
        )

    @mcp.tool()
    async def decide_additional_charge(
        charge_id: str,
        decision: Literal["approved", "rejected"],
        note: str = "",
    ) -> dict[str, Any]:
        """Approve or reject a worker's pending extra-charge request as the customer."""
        return await _run_tool(
            "decide_additional_charge", _CUSTOMER_ONLY,
            lambda p: backend_request(
                "PATCH", f"/api/charges/{_safe_id(charge_id, label='charge_id')}/decision", p,
                json_body={"decision": decision, "note": str(note or "").strip()[:1000]},
            ),
            span_attrs={"decision": decision},
        )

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
        if phase not in {"before", "after"}:
            raise ToolError("Phase must be 'before' or 'after'")
        raw_b64 = str(image_base64 or "").strip()
        resolved_mime = str(mime_type or "image/jpeg").strip().lower()
        if raw_b64.startswith("data:") and ";base64," in raw_b64:
            header, raw_b64 = raw_b64.split(";base64,", 1)
            resolved_mime = header[5:].strip().lower() or resolved_mime
        if resolved_mime == "image/jpg":
            resolved_mime = "image/jpeg"
        if not raw_b64:
            raise ToolError("image_base64 is required")
        if len(raw_b64) > _MAX_PHOTO_B64_CHARS:
            raise ToolError("Image payload exceeds 10 MB limit")
        try:
            content = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ToolError("Invalid base64 image payload") from exc
        if not content:
            raise ToolError("Decoded image payload is empty")

        ext_map = {"image/png": ".png", "image/webp": ".webp", "image/jpeg": ".jpg"}
        safe_name = filename.strip() or "work-photo.jpg"
        expected_ext = ext_map.get(resolved_mime)
        if expected_ext and not safe_name.lower().endswith(expected_ext):
            safe_name = f"work-photo{expected_ext}"

        return await _run_tool(
            "add_work_photo", _WORKER_ONLY,
            lambda p: backend_request(
                "POST", f"/api/bookings/{_safe_id(booking_id)}/work-photos", p,
                form_data={"phase": phase, "caption": str(caption or "").strip()[:500], "materials_used": str(materials_used or "").strip()[:500]},
                files={"file": (safe_name, content, resolved_mime)},
            ),
            span_attrs={"phase": phase},
        )

    @mcp.tool()
    async def get_work_photos(booking_id: str) -> list[dict[str, Any]]:
        """View uploaded before and after work photos for a booking."""
        return await _run_tool("get_work_photos", _ALL_ROLES, lambda p: backend_request("GET", f"/api/bookings/{_safe_id(booking_id)}/work-photos", p))

    @mcp.tool()
    async def complete_job(booking_id: str, otp: str) -> dict[str, Any]:
        """Complete an in-progress job using the customer's required 4-digit Completion OTP."""
        cleaned_otp = _validate_otp(otp, "Completion OTP")
        return await _run_tool(
            "complete_job", _WORKER_ONLY,
            lambda p: backend_request("POST", f"/api/bookings/{_safe_id(booking_id)}/verify-otp", p, json_body={"otp": cleaned_otp, "kind": "completion"}),
        )

    @mcp.tool()
    async def get_earnings_summary(period: Literal["today", "week", "month"] = "today") -> dict[str, Any]:
        """Retrieve verified earnings breakdown and payout history for the authenticated worker."""
        safe_period = period if period in {"today", "week", "month"} else "today"
        return await _run_tool(
            "get_earnings_summary", _WORKER_ONLY,
            lambda p: backend_request("GET", "/api/worker/payouts", p, params={"period": safe_period}),
            span_attrs={"period": safe_period},
        )
