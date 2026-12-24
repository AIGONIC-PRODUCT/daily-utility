import asyncio
import base64
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import jwt
from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

WORKSPACE = Path(__file__).resolve().parents[2]
BACKEND_DIR = WORKSPACE / "backend"
MCP_DIR = WORKSPACE / "mcp"
BOW_DIR = WORKSPACE / "bow"

sys.path.insert(0, str(BOW_DIR))

from config import settings as bow_settings  # noqa: E402
from features.agent.context import build_mcp_tools  # noqa: E402
from features.agent.router import classify_intent_and_sentiment  # noqa: E402
from features.agent.schemas import AgentChatRequest, AgentConfirmRequest  # noqa: E402
from features.agent.service import AgentService  # noqa: E402
from features.mcp_bridge import MCPToolCallError, mcp_client  # noqa: E402

BACKEND_PORT = 18020
MCP_PORT = 18021
BACKEND_URL = f"http://127.0.0.1:{BACKEND_PORT}"
MCP_URL = f"http://127.0.0.1:{MCP_PORT}/mcp"
MCP_HEALTH_URL = f"http://127.0.0.1:{MCP_PORT}/health"


class FakeWorkerLifecycleLLM:
    """Simulates a Worker Agent accepting a job and reporting jobs."""

    def bind_tools(self, _tools):
        return self

    async def ainvoke(self, messages):
        last = messages[-1]
        content = str(getattr(last, "content", "")).lower()
        if last.__class__.__name__ == "ToolMessage":
            return AIMessage(content="Here are your current jobs and offers.")
        if "accept job" in content:
            booking_ref = content.split("accept job", 1)[1].strip().split()[0]
            return AIMessage(
                content="",
                tool_calls=[{"id": f"c-{uuid4().hex[:6]}", "name": "accept_job", "args": {"booking_id": booking_ref}}],
            )
        return AIMessage(
            content="",
            tool_calls=[{"id": f"c-{uuid4().hex[:6]}", "name": "get_my_jobs", "args": {}}],
        )


def start_process(cwd: Path, cmd: list[str], extra_env: dict[str, str]) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(extra_env)
    return subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_process(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def wait_for_http(url: str, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code < 500:
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url}")


def make_user_jwt(user_id: str, role: str) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": user_id,
            "role": role,
            "iss": bow_settings.jwt_issuer,
            "aud": bow_settings.jwt_audience,
            "iat": now,
            "exp": now + 3600,
        },
        bow_settings.jwt_secret,
        algorithm=bow_settings.jwt_algorithm,
    )


async def run_tests() -> None:
    # 1. Verify Customer Agent vs Worker Agent role-scoped tool registries & router
    cust_tool_names = {t.name for t in build_mcp_tools("tok", role="customer")}
    worker_tool_names = {t.name for t in build_mcp_tools("tok", role="worker")}

    assert "create_booking" in cust_tool_names and "review_worker" in cust_tool_names and "get_invoice" in cust_tool_names
    assert {"get_booking_status", "reschedule_booking", "get_worker_location", "decide_additional_charge", "get_work_photos"}.issubset(cust_tool_names)
    assert "get_my_jobs" not in cust_tool_names and "update_job_status" not in cust_tool_names
    assert "set_worker_availability" not in cust_tool_names and "add_work_photo" not in cust_tool_names

    assert {
        "get_my_jobs",
        "set_worker_availability",
        "accept_job",
        "reject_job",
        "update_job_status",
        "complete_job",
        "request_additional_charge",
        "add_work_photo",
        "get_work_photos",
        "get_booking_details",
        "get_booking_status",
        "get_earnings_summary",
        "get_payment_status",
        "get_booking_messages",
        "send_booking_message",
    } == worker_tool_names
    assert "create_booking" not in worker_tool_names and "review_worker" not in worker_tool_names and "decide_additional_charge" not in worker_tool_names

    r_w_jobs = classify_intent_and_sentiment("show my pending job offers", role="worker")
    assert r_w_jobs.intent == "job_list" and not r_w_jobs.fast_path
    r_w_otp = classify_intent_and_sentiment("mark in_progress with otp 1234", role="worker")
    assert r_w_otp.intent == "job_status"
    r_c_pay = classify_intent_and_sentiment("check my invoice and payment status", role="customer")
    assert r_c_pay.intent == "payment_invoice"
    print("[PASS] CustomerAgent vs WorkerAgent tool isolation and intent routing verified")

    # 2. Spin up Backend + MCP + PostgreSQL to verify all 6 new MCP tools & OTP enforcement live
    engine = create_engine(bow_settings.sqlalchemy_database_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        service_row = db.execute(
            text(
                "SELECT id, category, worker_category FROM services WHERE active = true "
                "AND (lower(name) LIKE '%plumb%' OR lower(category) LIKE '%plumb%') LIMIT 1"
            )
        ).first()
        assert service_row is not None
        service_id = service_row[0]
        worker_cat = service_row[2] or service_row[1]

    cust_id = f"wc-cust-{uuid4().hex[:8]}"
    worker_id = f"wc-wrk-{uuid4().hex[:8]}"
    worker_2_id = f"wc-wrk2-{uuid4().hex[:8]}"
    created_booking_ids: list[str] = []
    created_threads: list[str] = []

    with SessionLocal() as db:
        db.execute(
            text(
                "INSERT INTO users (id, name, email, mobile, role, is_verified, is_active, created_at, updated_at) "
                "VALUES (:id, 'Cust Lifecycle', :email, :mobile, 'customer', true, true, now(), now())"
            ),
            {"id": cust_id, "email": f"{cust_id}@test.local", "mobile": f"+919701{uuid4().hex[:6]}"[:20]},
        )
        for wid, wname in [(worker_id, "Raju Plumber"), (worker_2_id, "Kumar Plumber")]:
            db.execute(
                text(
                    "INSERT INTO users (id, name, email, mobile, role, is_verified, is_active, created_at, updated_at) "
                    "VALUES (:id, :name, :email, :mobile, 'worker', true, true, now(), now())"
                ),
                {"id": wid, "name": wname, "email": f"{wid}@test.local", "mobile": f"+919702{uuid4().hex[:6]}"[:20]},
            )
            db.execute(
                text(
                    "INSERT INTO worker_profiles (user_id, category, skills, experience_years, daily_pay, availability, is_available, location, service_radius_km, working_hours, bio, verification_status, created_at) "
                    "VALUES (:uid, :cat, 'Pipe fix', 5, 500, 'Full time', true, 'Chennai', 15, '9 AM - 6 PM', 'Licensed technician', 'Approved', now())"
                ),
                {"uid": wid, "cat": worker_cat},
            )
        db.commit()

    orig_backend = bow_settings.backend_url
    orig_mcp = bow_settings.mcp_server_url
    bow_settings.backend_url = BACKEND_URL
    bow_settings.mcp_server_url = MCP_URL
    mcp_client._base_url = MCP_URL

    backend_proc = None
    mcp_proc = None
    try:
        backend_proc = start_process(
            BACKEND_DIR,
            [str(BACKEND_DIR / ".venv/bin/python"), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(BACKEND_PORT)],
            {"PORT": str(BACKEND_PORT)},
        )
        mcp_proc = start_process(
            MCP_DIR,
            [str(MCP_DIR / ".venv/bin/python"), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(MCP_PORT)],
            {"BACKEND_URL": BACKEND_URL, "MCP_HOST": "127.0.0.1", "MCP_PORT": str(MCP_PORT), "LOGFIRE_SEND_TO_LOGFIRE": "false"},
        )
        wait_for_http(f"{BACKEND_URL}/api/health")
        wait_for_http(MCP_HEALTH_URL)

        cust_tok = make_user_jwt(cust_id, "customer")
        worker_tok = make_user_jwt(worker_id, "worker")
        worker2_tok = make_user_jwt(worker_2_id, "worker")

        # Role enforcement at MCP layer: customer cannot invoke worker tools
        try:
            await mcp_client.call_tool("get_my_jobs", {}, cust_tok)
            raise AssertionError("Customer should be blocked from calling get_my_jobs")
        except MCPToolCallError:
            pass

        # Customer creates a booking via MCP
        sched = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        created = await mcp_client.call_tool(
            "create_booking",
            {
                "service_id": service_id,
                "scheduled_at": sched,
                "address": "15 Besant Nagar, Chennai",
                "instructions": "Bathroom tap leak",
                "idempotency_key": f"idem-{uuid4().hex[:10]}",
            },
            cust_tok,
        )
        bid = created["id"]
        created_booking_ids.append(bid)
        assert created["status"] in {"pending", "assigned"}

        with SessionLocal() as db:
            otps = db.execute(
                text("SELECT booking_otp, completion_otp FROM bookings WHERE id = :id"),
                {"id": bid},
            ).first()
            arrival_otp, completion_otp = otps[0], otps[1]

        # Phase 2 Before service: get_booking_status & reschedule_booking & set_worker_availability
        st_before = await mcp_client.call_tool("get_booking_status", {"booking_id": bid}, cust_tok)
        assert st_before["status"] in {"pending", "assigned"} and st_before["next_step"]
        resched_time = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        resched_out = await mcp_client.call_tool(
            "reschedule_booking",
            {"booking_id": bid, "scheduled_at": resched_time, "reason": "Prefer day after tomorrow"},
            cust_tok,
        )
        assert resched_out["reschedule_fee_amount"] == 0.0 and resched_out["booking"]["status"] == "pending"

        avail_off = await mcp_client.call_tool("set_worker_availability", {"is_available": False}, worker2_tok)
        assert avail_off["is_available"] is False
        avail_on = await mcp_client.call_tool("set_worker_availability", {"is_available": True}, worker2_tok)
        assert avail_on["is_available"] is True

        # 2a. get_my_jobs + reject_job by worker_2 (verify offer declines cleanly)
        jobs_w2 = await mcp_client.call_tool("get_my_jobs", {}, worker2_tok)
        assert any(j["id"] == bid for j in jobs_w2["jobs"]), "Expected pending offer in worker_2 jobs"
        rej = await mcp_client.call_tool("reject_job", {"booking_id": bid}, worker2_tok)
        assert rej["id"] == bid

        # 2b. Worker Agent HITL accept_job via AgentService
        worker_svc = AgentService(llm_factory=FakeWorkerLifecycleLLM)
        w_res = await worker_svc.handle_message(
            AgentChatRequest(message=f"accept job {bid}"),
            worker_tok,
        )
        created_threads.append(f"{worker_id}:{w_res.thread_id}")
        assert w_res.status == "awaiting_confirmation"
        assert w_res.agent_role == "worker"
        assert w_res.pending_action.tool_name == "accept_job"

        w_conf = await worker_svc.handle_confirmation(
            AgentConfirmRequest(thread_id=w_res.thread_id, action_id=w_res.pending_action.action_id, decision="approve"),
            worker_tok,
        )
        assert w_conf.status == "completed" and "accepted" in w_conf.reply.lower()

        # Worker Agent get_my_jobs query returns UI card with accepted job
        w_list = await worker_svc.handle_message(
            AgentChatRequest(message="show my accepted jobs", thread_id=w_res.thread_id),
            worker_tok,
        )
        assert w_list.agent_role == "worker"
        assert w_list.ui_card and w_list.ui_card.type == "bookings_list"

        # 2c. update_job_status enforcing status transitions + Arrival/Completion OTPs + get_worker_location
        s1 = await mcp_client.call_tool("update_job_status", {"booking_id": bid, "status": "on_the_way"}, worker_tok)
        assert s1["status"] == "on_the_way"
        loc_empty = await mcp_client.call_tool("get_worker_location", {"booking_id": bid}, cust_tok)
        assert loc_empty["booking_id"] == bid and loc_empty["location"] is None
        loc_post = httpx.post(
            f"{BACKEND_URL}/api/bookings/{bid}/location",
            headers={"Authorization": f"Bearer {worker_tok}"},
            json={"latitude": 13.0827, "longitude": 80.2707, "accuracy_m": 12.0},
            timeout=5.0,
        )
        assert loc_post.status_code == 200, loc_post.text
        loc_live = await mcp_client.call_tool("get_worker_location", {"booking_id": bid}, cust_tok)
        assert abs(loc_live["latitude"] - 13.0827) < 0.001

        s2 = await mcp_client.call_tool("update_job_status", {"booking_id": bid, "status": "arrived"}, worker_tok)
        assert s2["status"] == "arrived"

        # Missing or wrong Arrival OTP MUST be rejected
        try:
            await mcp_client.call_tool("update_job_status", {"booking_id": bid, "status": "in_progress"}, worker_tok)
            raise AssertionError("in_progress without Arrival OTP must fail")
        except MCPToolCallError:
            pass

        wrong_otp = "0000" if arrival_otp != "0000" else "9999"
        try:
            await mcp_client.call_tool("update_job_status", {"booking_id": bid, "status": "in_progress", "otp": wrong_otp}, worker_tok)
            raise AssertionError("in_progress with wrong Arrival OTP must fail")
        except MCPToolCallError:
            pass

        # Real Arrival OTP moves booking to in_progress
        s3 = await mcp_client.call_tool(
            "update_job_status",
            {"booking_id": bid, "status": "in_progress", "otp": arrival_otp},
            worker_tok,
        )
        assert s3["status"] == "in_progress" and s3["booking_otp_verified"] is True

        # 2d. get_booking_messages & send_booking_message between customer and worker
        sent_c = await mcp_client.call_tool(
            "send_booking_message",
            {"booking_id": bid, "message": "Please ring the side gate bell."},
            cust_tok,
        )
        assert "side gate bell" in sent_c["message"]
        sent_w = await mcp_client.call_tool(
            "send_booking_message",
            {"booking_id": bid, "message": "Reached and working on the tap."},
            worker_tok,
        )
        assert "working on the tap" in sent_w["message"]
        msgs = await mcp_client.call_tool("get_booking_messages", {"booking_id": bid}, cust_tok)
        assert len(msgs) == 2

        # Phase 2 While in progress: request_additional_charge -> decide_additional_charge, add_work_photo -> get_work_photos
        chg = await mcp_client.call_tool(
            "request_additional_charge",
            {
                "booking_id": bid,
                "description": "Replace corroded brass angle valve",
                "items": [{"name": "Brass angle valve", "quantity": 1, "unit_price": 250}],
                "labour_amount": 100.0,
            },
            worker_tok,
        )
        assert chg["status"] == "pending" and chg["requested_amount"] == 350.0
        chg_dec = await mcp_client.call_tool(
            "decide_additional_charge",
            {"charge_id": chg["id"], "decision": "approved", "note": "Okay please replace"},
            cust_tok,
        )
        assert chg_dec["status"] == "approved"

        # Minimal valid 1x1 PNG header + data
        tiny_png_b64 = base64.b64encode(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
            b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
        ).decode("ascii")
        photo_res = await mcp_client.call_tool(
            "add_work_photo",
            {
                "booking_id": bid,
                "phase": "before",
                "image_base64": tiny_png_b64,
                "caption": "Leaking tap joint before fix",
                "materials_used": "Teflon tape + valve",
                "filename": "before.png",
                "mime_type": "image/png",
            },
            worker_tok,
        )
        assert photo_res["phase"] == "before" and "/api/work-photos/" in photo_res["url"]
        photos_list = await mcp_client.call_tool("get_work_photos", {"booking_id": bid}, cust_tok)
        assert len(photos_list) == 1 and photos_list[0]["id"] == photo_res["id"]

        # Wrong Completion OTP rejected; valid Completion OTP via complete_job completes booking
        wrong_comp = "0000" if completion_otp != "0000" else "9999"
        try:
            await mcp_client.call_tool("complete_job", {"booking_id": bid, "otp": wrong_comp}, worker_tok)
            raise AssertionError("Wrong Completion OTP must fail")
        except MCPToolCallError:
            pass

        s4 = await mcp_client.call_tool(
            "complete_job",
            {"booking_id": bid, "otp": completion_otp},
            worker_tok,
        )
        assert s4["status"] == "completed" and s4["completion_otp_verified"] is True

        # 2e. get_payment_status -> cash payment flow -> get_invoice
        pay_before = await mcp_client.call_tool("get_payment_status", {"booking_id": bid}, cust_tok)
        assert pay_before["invoice_status"] == "not_generated"
        try:
            await mcp_client.call_tool("get_invoice", {"booking_id": bid}, cust_tok)
            raise AssertionError("get_invoice must reject unpaid bookings")
        except MCPToolCallError:
            pass

        # Worker sets platform fee and customer confirms before cash payment selection -> invoice becomes generated
        fee_set = httpx.patch(
            f"{BACKEND_URL}/api/invoices/{bid}/platform-fee",
            headers={"Authorization": f"Bearer {worker_tok}"},
            json={"platform_fee": 50},
            timeout=5.0,
        )
        assert fee_set.status_code == 200, fee_set.text
        fee_conf = httpx.post(
            f"{BACKEND_URL}/api/bookings/{bid}/platform-fee/confirm",
            headers={"Authorization": f"Bearer {worker_tok}"},
            timeout=5.0,
        )
        assert fee_conf.status_code == 200, fee_conf.text
        cash_sel = httpx.post(
            f"{BACKEND_URL}/api/payments/{bid}/cash/select",
            headers={"Authorization": f"Bearer {cust_tok}"},
            timeout=5.0,
        )
        assert cash_sel.status_code == 200, cash_sel.text
        cash_rcv = httpx.post(
            f"{BACKEND_URL}/api/payments/{bid}/cash/receive",
            headers={"Authorization": f"Bearer {worker_tok}"},
            json={"note": "Received in cash"},
            timeout=5.0,
        )
        assert cash_rcv.status_code == 200, cash_rcv.text

        pay_after = await mcp_client.call_tool("get_payment_status", {"booking_id": bid}, cust_tok)
        assert pay_after["payment_status"] == "paid" and pay_after["invoice_status"] == "generated"
        inv = await mcp_client.call_tool("get_invoice", {"booking_id": bid}, cust_tok)
        assert inv["invoice_number"] and float(inv["total_amount"]) > 0

        # 2f. review_worker + get_earnings_summary after completion and payment
        rev = await mcp_client.call_tool(
            "review_worker",
            {"booking_id": bid, "rating": 5, "comment": "Fixed quickly and cleanly."},
            cust_tok,
        )
        assert rev["rating"] == 5 and rev["booking_id"] == created["code"]

        earn = await mcp_client.call_tool("get_earnings_summary", {"period": "today"}, worker_tok)
        assert "summary" in earn and "payouts" in earn and earn["summary"]["gross_earnings"] > 0

        print("[PASS] Phase 1 + Phase 2 Customer & Worker MCP tools, photo multipart upload, charges, OTP & earnings verified live")
    finally:
        bow_settings.backend_url = orig_backend
        bow_settings.mcp_server_url = orig_mcp
        mcp_client._base_url = orig_mcp
        stop_process(mcp_proc)
        stop_process(backend_proc)
        with SessionLocal() as db:
            if created_booking_ids:
                photo_paths = db.execute(
                    text("SELECT storage_path FROM booking_work_photos WHERE booking_id = ANY(:ids)"),
                    {"ids": created_booking_ids},
                ).scalars().all()
                for rel_name in photo_paths:
                    p = BACKEND_DIR / "uploads" / Path(rel_name).name
                    if p.exists():
                        p.unlink()
                db.execute(text("DELETE FROM booking_work_photos WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM charge_requests WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM booking_locations WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM reviews WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM booking_messages WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM invoices WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM booking_offers WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM booking_events WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM notifications WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM bookings WHERE id = ANY(:ids)"), {"ids": created_booking_ids})
            db.execute(text("DELETE FROM conversation_session WHERE user_id = ANY(:uids)"), {"uids": [cust_id, worker_id, worker_2_id]})
            if created_threads:
                db.execute(text("DELETE FROM checkpoints WHERE thread_id = ANY(:tids)"), {"tids": created_threads})
                db.execute(text("DELETE FROM checkpoint_writes WHERE thread_id = ANY(:tids)"), {"tids": created_threads})
                db.execute(text("DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:tids)"), {"tids": created_threads})
            db.execute(text("DELETE FROM agent_pending_actions WHERE user_id = ANY(:uids)"), {"uids": [cust_id, worker_id, worker_2_id]})
            db.execute(text("DELETE FROM agent_user_memories WHERE user_id = ANY(:uids)"), {"uids": [cust_id, worker_id, worker_2_id]})
            db.execute(text("DELETE FROM idempotency_records WHERE user_id = ANY(:uids)"), {"uids": [cust_id, worker_id, worker_2_id]})
            db.execute(text("DELETE FROM worker_profiles WHERE user_id = ANY(:uids)"), {"uids": [worker_id, worker_2_id]})
            db.execute(text("DELETE FROM users WHERE id = ANY(:uids)"), {"uids": [cust_id, worker_id, worker_2_id]})
            db.commit()


if __name__ == "__main__":
    asyncio.run(run_tests())
