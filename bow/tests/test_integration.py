import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import jwt
import websockets
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.orm import sessionmaker

WORKSPACE = Path(__file__).resolve().parents[2]
BACKEND_DIR = WORKSPACE / "backend"
MCP_DIR = WORKSPACE / "mcp"
BOW_DIR = WORKSPACE / "bow"

sys.path.insert(0, str(BOW_DIR))

from config import settings as bow_settings  # noqa: E402
from features.mcp_bridge.client import BowMCPClient, MCPAuthError, MCPToolCallError, MCPUnavailableError  # noqa: E402

BACKEND_PORT = 18000
MCP_PORT = 18001
BOW_PORT = 18002
BACKEND_URL = f"http://127.0.0.1:{BACKEND_PORT}"
MCP_URL = f"http://127.0.0.1:{MCP_PORT}/mcp"
MCP_HEALTH_URL = f"http://127.0.0.1:{MCP_PORT}/health"
BOW_URL = f"http://127.0.0.1:{BOW_PORT}"


def wait_for_http(url: str, proc: subprocess.Popen | None = None, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"Process for {url} exited early ({proc.returncode}):\n{out}")
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code < 500 or r.status_code == 503:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Service at {url} did not start within {timeout}s")


def start_process(cwd: Path, cmd: list[str], extra_env: dict[str, str]) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(extra_env)
    return subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def stop_process(proc: subprocess.Popen | None) -> str:
    if proc is None:
        return ""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    return proc.stdout.read() if proc.stdout else ""


def make_gateway_service_token() -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": "svc:aigonic-backend",
            "iss": "aigonic-backend",
            "aud": "aigonic-bow",
            "iat": now,
            "exp": now + timedelta(seconds=60),
        },
        bow_settings.service_auth_secret,
        algorithm="HS256",
    )


def bow_headers(user_jwt: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {user_jwt}",
        "X-Service-Token": make_gateway_service_token(),
    }


def make_user_jwt(user_id: str, role: str, org_id: str | None = None, *, expired: bool = False, secret: str | None = None, audience: str = "aigonic-api", issuer: str = "aigonic-backend") -> str:
    now = datetime.now(timezone.utc)
    exp = now - timedelta(minutes=5) if expired else now + timedelta(minutes=15)
    payload = {
        "sub": user_id,
        "role": role,
        "iss": issuer,
        "aud": audience,
        "token_type": "user",
        "iat": now,
        "exp": exp,
    }
    if org_id:
        payload["org_id"] = org_id
    return jwt.encode(payload, secret or bow_settings.jwt_secret, algorithm="HS256")


async def run_all_tests() -> None:
    db_url = bow_settings.sqlalchemy_database_url
    engine = create_engine(db_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine)

    # Record baseline counts before tests
    with SessionLocal() as db:
        baseline_users = db.execute(text("SELECT COUNT(*) FROM users")).scalar()
        baseline_services = db.execute(text("SELECT COUNT(*) FROM services")).scalar()
        baseline_bookings = db.execute(text("SELECT COUNT(*) FROM bookings")).scalar()
        service_id = db.execute(text("SELECT id FROM services WHERE active = true ORDER BY id LIMIT 1")).scalar()

    uid_a = f"test-user-a-{uuid4().hex[:8]}"
    uid_b = f"test-user-b-{uuid4().hex[:8]}"
    uid_org_a = f"test-org-a-{uuid4().hex[:8]}"
    uid_org_b = f"test-org-b-{uuid4().hex[:8]}"
    uid_agency_a = f"test-ag-a-{uuid4().hex[:8]}"
    uid_agency_b = f"test-ag-b-{uuid4().hex[:8]}"
    org_a = f"org-a-{uuid4().hex[:6]}"
    org_b = f"org-b-{uuid4().hex[:6]}"
    test_user_ids = [uid_a, uid_b, uid_org_a, uid_org_b, uid_agency_a, uid_agency_b]

    # Insert isolated synthetic test users (cleaned up in finally)
    with SessionLocal() as db:
        for uid, role, org, mob_suffix in [
            (uid_a, "customer", None, "901"),
            (uid_b, "customer", None, "902"),
            (uid_org_a, "customer", org_a, "903"),
            (uid_org_b, "customer", org_b, "904"),
            (uid_agency_a, "agency", org_a, "905"),
            (uid_agency_b, "agency", org_b, "906"),
        ]:
            db.execute(
                text(
                    "INSERT INTO users (id, name, email, mobile, role, organization_id, is_verified, is_active, created_at, updated_at) "
                    "VALUES (:id, :name, :email, :mobile, :role, :org, true, true, now(), now())"
                ),
                {
                    "id": uid,
                    "name": f"Test {uid}",
                    "email": f"{uid}@test.local",
                    "mobile": f"+9199999{uuid4().hex[:4]}{mob_suffix}"[:20],
                    "role": role,
                    "org": org,
                },
            )
        db.commit()

    backend_proc = None
    mcp_proc = None
    bow_proc = None
    bow_logs = ""
    created_booking_ids: list[str] = []

    try:
        # Start Backend on test port pointing at test BOW port
        backend_proc = start_process(
            BACKEND_DIR,
            [str(BACKEND_DIR / ".venv/bin/python"), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(BACKEND_PORT)],
            {"LOGFIRE_SEND_TO_LOGFIRE": "false", "BOW_URL": BOW_URL},
        )
        wait_for_http(f"{BACKEND_URL}/api/health")

        # Start BOW while MCP is DOWN first -> test graceful startup & degradation
        bow_proc = start_process(
            BOW_DIR,
            [str(BOW_DIR / ".venv/bin/python"), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(BOW_PORT)],
            {
                "BACKEND_URL": BACKEND_URL,
                "MCP_SERVER_URL": MCP_URL,
                "MCP_MAX_RETRIES": "1",
                "LOGFIRE_SEND_TO_LOGFIRE": "false",
            },
        )
        wait_for_http(f"{BOW_URL}/health")

        token_a = make_user_jwt(uid_a, "customer")
        token_b = make_user_jwt(uid_b, "customer")
        token_org_a = make_user_jwt(uid_org_a, "customer", org_a)
        token_org_b = make_user_jwt(uid_org_b, "customer", org_b)
        token_agency_a = make_user_jwt(uid_agency_a, "agency", org_a)
        token_agency_b = make_user_jwt(uid_agency_b, "agency", org_b)

        # 5. Operational Test: BOW handles MCP downtime gracefully
        r = httpx.get(f"{BOW_URL}/health", timeout=5.0)
        assert r.status_code == 200 and r.json()["status"] == "degraded", f"Expected degraded BOW health: {r.text}"
        r = httpx.post(
            f"{BOW_URL}/mcp/call",
            headers=bow_headers(token_a),
            json={"tool_name": "list_my_bookings", "arguments": {}},
            timeout=10.0,
        )
        assert r.status_code == 503, f"Expected 503 when MCP is down, got {r.status_code}: {r.text}"
        print("[PASS] Operational: BOW starts and degrades gracefully (503) when MCP is down")

        # Start MCP server on test port
        mcp_proc = start_process(
            MCP_DIR,
            [str(MCP_DIR / ".venv/bin/python"), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(MCP_PORT)],
            {
                "BACKEND_URL": BACKEND_URL,
                "MCP_HOST": "127.0.0.1",
                "MCP_PORT": str(MCP_PORT),
                "LOGFIRE_SEND_TO_LOGFIRE": "false",
            },
        )
        wait_for_http(MCP_HEALTH_URL)

        # Check Backend /api/health includes BOW reachability
        be_h = httpx.get(f"{BACKEND_URL}/api/health", timeout=5.0).json()
        assert be_h["status"] == "ok" and be_h["bow"]["reachable"] is True, be_h

        # Check MCP /health & BOW /health
        mh = httpx.get(MCP_HEALTH_URL, timeout=5.0).json()
        bh = httpx.get(f"{BOW_URL}/health", timeout=5.0).json()
        assert mh["status"] == "ok" and mh["stateless_http"] is True, mh
        assert bh["status"] == "ok" and bh["service"] == "Aigonic-daily-utility" and bh["mcp"]["reachable"] is True, bh
        assert mh["service"] != bh["service"], f"MCP inherited BOW service name: {mh['service']}"
        print("[PASS] Operational & Observability: Distinct service names and healthy MCP + BOW endpoints")

        # 1. Authentication Tests
        # 1a. Missing auth to BOW/MCP and direct BOW bypass without X-Service-Token
        assert httpx.post(f"{BOW_URL}/mcp/call", json={"tool_name": "list_my_bookings", "arguments": {}}).status_code == 401
        assert httpx.post(
            f"{BOW_URL}/mcp/call",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"tool_name": "list_my_bookings", "arguments": {}},
        ).status_code == 401
        assert httpx.post(MCP_URL, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
        # 1b. Expired / invalid tokens
        expired_tok = make_user_jwt(uid_a, "customer", expired=True)
        bad_sig_tok = make_user_jwt(uid_a, "customer", secret="wrong-secret-key-123456")
        wrong_aud_tok = make_user_jwt(uid_a, "customer", audience="wrong-audience")
        for bad_tok in (expired_tok, bad_sig_tok, wrong_aud_tok):
            res = httpx.post(
                f"{BOW_URL}/mcp/call",
                headers=bow_headers(bad_tok),
                json={"tool_name": "list_my_bookings", "arguments": {}},
                timeout=5.0,
            )
            assert res.status_code == 401, f"Expected 401 for bad token, got {res.status_code}: {res.text}"

        # 1c. Missing X-Service-Token directly against MCP even with valid mcp_token
        exch = httpx.post(f"{BACKEND_URL}/api/auth/mcp-token", headers={"Authorization": f"Bearer {token_a}"}, timeout=5.0)
        assert exch.status_code == 200, exch.text
        mcp_tok_a = exch.json()["access_token"]
        direct_no_svc = httpx.post(
            MCP_URL,
            headers={"Authorization": f"Bearer {mcp_tok_a}", "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            timeout=5.0,
        )
        assert direct_no_svc.status_code == 401, f"Expected 401 without X-Service-Token: {direct_no_svc.status_code}"
        # Also test direct Backend access with mcp_token WITHOUT X-Service-Token -> rejected!
        direct_backend_no_svc = httpx.get(
            f"{BACKEND_URL}/api/bookings",
            headers={"Authorization": f"Bearer {mcp_tok_a}"},
            timeout=5.0,
        )
        assert direct_backend_no_svc.status_code == 401, f"Backend should reject mcp_token without X-Service-Token: {direct_backend_no_svc.status_code}"
        print("[PASS] Auth: Missing, expired, invalid-sig, wrong-aud, and missing X-Service-Token rejected")

        # 1d. Direct /mcp/call blocks mutating booking tools (409) so confirmation gate cannot be bypassed;
        # User A creates booking via Backend with Idempotency-Key (spoofed customer_id in payload ignored)
        sched = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        idem_key = f"idem-{uuid4().hex}"
        blocked_res = httpx.post(
            f"{BOW_URL}/mcp/call",
            headers=bow_headers(token_a),
            json={
                "tool_name": "create_booking",
                "arguments": {
                    "service_id": service_id,
                    "scheduled_at": sched,
                    "address": "123 Anna Nagar, Chennai",
                    "instructions": "Kitchen sink leak",
                    "idempotency_key": idem_key,
                },
            },
            timeout=10.0,
        )
        assert blocked_res.status_code == 409, f"Expected 409 on direct mutating /mcp/call: {blocked_res.status_code} {blocked_res.text}"

        create_res = httpx.post(
            f"{BACKEND_URL}/api/bookings",
            headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": idem_key},
            json={
                "service_id": service_id,
                "booking_type": "scheduled",
                "scheduled_at": sched,
                "address": "123 Anna Nagar, Chennai",
                "instructions": "Kitchen sink leak",
                "customer_id": uid_b,  # Spoof attempt
            },
            timeout=10.0,
        )
        assert create_res.status_code == 201, create_res.text
        booking_a = create_res.json()
        created_booking_ids.append(booking_a["id"])
        assert booking_a["customer_id"] == uid_a, "Spoofed customer_id must never be trusted!"

        # 1e. User B cannot read via MCP or modify User A's booking
        r_b_read = httpx.post(
            f"{BOW_URL}/mcp/call",
            headers=bow_headers(token_b),
            json={"tool_name": "get_booking_details", "arguments": {"booking_id": booking_a["id"]}},
            timeout=10.0,
        )
        assert r_b_read.status_code == 400, f"User B should be blocked on get_booking_details: {r_b_read.status_code} {r_b_read.text}"
        for tool_name, args in [
            ("update_booking", {"booking_id": booking_a["id"], "address": "Hacked Address"}),
            ("cancel_booking", {"booking_id": booking_a["id"], "reason": "Unauthorized"}),
        ]:
            r_b = httpx.post(
                f"{BOW_URL}/mcp/call",
                headers=bow_headers(token_b),
                json={"tool_name": tool_name, "arguments": args},
                timeout=10.0,
            )
            assert r_b.status_code == 409, f"Direct /mcp/call mutation should return 409 on {tool_name}: {r_b.status_code} {r_b.text}"
        r_b_patch = httpx.patch(
            f"{BACKEND_URL}/api/bookings/{booking_a['id']}",
            headers={"Authorization": f"Bearer {token_b}"},
            json={"address": "Hacked Address"},
            timeout=10.0,
        )
        assert r_b_patch.status_code in (403, 404), f"User B should be blocked on PATCH booking: {r_b_patch.status_code}"

        # 1f. Organization A vs Organization B isolation (including agency admins!)
        create_org_a = httpx.post(
            f"{BACKEND_URL}/api/bookings",
            headers={"Authorization": f"Bearer {token_org_a}", "Idempotency-Key": f"idem-{uuid4().hex}"},
            json={
                "service_id": service_id,
                "booking_type": "scheduled",
                "scheduled_at": sched,
                "address": "Org A Office, Chennai",
            },
            timeout=10.0,
        )
        assert create_org_a.status_code == 201, create_org_a.text
        booking_org_a = create_org_a.json()
        created_booking_ids.append(booking_org_a["id"])
        assert booking_org_a["organization_id"] == org_a

        # Agency B cannot see Org A's booking, while Agency A can see it via MCP
        r_ag_b = httpx.post(
            f"{BOW_URL}/mcp/call",
            headers=bow_headers(token_agency_b),
            json={"tool_name": "get_booking_details", "arguments": {"booking_id": booking_org_a["id"]}},
            timeout=10.0,
        )
        assert r_ag_b.status_code == 400, f"Org B agency must NOT access Org A booking: {r_ag_b.text}"
        r_ag_a = httpx.post(
            f"{BOW_URL}/mcp/call",
            headers=bow_headers(token_agency_a),
            json={"tool_name": "get_booking_details", "arguments": {"booking_id": booking_org_a["id"]}},
            timeout=10.0,
        )
        assert r_ag_a.status_code == 200, f"Org A agency should access Org A booking: {r_ag_a.text}"
        print("[PASS] Auth & Multi-Tenant Isolation: Cross-user, cross-org, and argument spoofing blocked")

        # 2. Session & Idempotency Tests
        # 2a. Retry same create_booking with same idempotency_key -> NO duplicate created
        dup_res = httpx.post(
            f"{BACKEND_URL}/api/bookings",
            headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": idem_key},
            json={
                "service_id": service_id,
                "booking_type": "scheduled",
                "scheduled_at": sched,
                "address": "123 Anna Nagar, Chennai",
                "instructions": "Kitchen sink leak",
            },
            timeout=10.0,
        )
        assert dup_res.status_code == 201, dup_res.text
        assert dup_res.json()["id"] == booking_a["id"], "Idempotency retry created duplicate booking!"

        # 2b. Restart MCP server mid-flight -> BOW automatically reconnects without session error
        stop_process(mcp_proc)
        mcp_proc = start_process(
            MCP_DIR,
            [str(MCP_DIR / ".venv/bin/python"), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(MCP_PORT)],
            {
                "BACKEND_URL": BACKEND_URL,
                "MCP_HOST": "127.0.0.1",
                "MCP_PORT": str(MCP_PORT),
                "LOGFIRE_SEND_TO_LOGFIRE": "false",
            },
        )
        wait_for_http(MCP_HEALTH_URL)
        after_restart = httpx.post(
            f"{BOW_URL}/mcp/call",
            headers=bow_headers(token_a),
            json={"tool_name": "list_my_bookings", "arguments": {}},
            timeout=10.0,
        )
        assert after_restart.status_code == 200, f"BOW failed to recover after MCP restart: {after_restart.text}"
        assert any(b["id"] == booking_a["id"] for b in after_restart.json()["result"])
        print("[PASS] Session & Idempotency: Safe recovery after MCP restart + zero duplicate bookings")

        # 3. Concurrency test on booking modification + cancel
        async with httpx.AsyncClient(timeout=10.0) as ac:
            t1 = ac.patch(
                f"{BACKEND_URL}/api/bookings/{booking_a['id']}",
                headers={"Authorization": f"Bearer {token_a}"},
                json={"instructions": "Update 1"},
            )
            t2 = ac.patch(
                f"{BACKEND_URL}/api/bookings/{booking_a['id']}",
                headers={"Authorization": f"Bearer {token_a}"},
                json={"instructions": "Update 2"},
            )
            r1, r2 = await asyncio.gather(t1, t2)
            assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)

        c_res = httpx.post(
            f"{BACKEND_URL}/api/bookings/{booking_a['id']}/cancel",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"reason": "Test complete"},
            timeout=10.0,
        )
        assert c_res.status_code == 200 and c_res.json()["status"] == "cancelled", c_res.text
        print("[PASS] Database & Concurrency: Concurrent updates and transactional cancel succeeded")

        # 4. Distributed Tracing & Gateway E2E test (Client -> Backend -> Bow -> MCP -> Backend)
        trace_id = uuid4().hex
        traceparent = f"00-{trace_id}-{uuid4().hex[:16]}-01"
        traced_res = httpx.post(
            f"{BOW_URL}/mcp/call",
            headers={**bow_headers(token_a), "traceparent": traceparent},
            json={"tool_name": "get_booking_details", "arguments": {"booking_id": booking_a["id"]}},
            timeout=10.0,
        )
        assert traced_res.status_code == 200, traced_res.text

        # Test Client -> Backend /api/agent/chat, /api/agent/threads & WS /api/ws/agent gateway relay
        gw_chat = httpx.post(
            f"{BACKEND_URL}/api/agent/chat",
            headers={"Authorization": f"Bearer {token_a}", "traceparent": traceparent},
            json={"message": "hi", "mode": "voice"},
            timeout=10.0,
        )
        assert gw_chat.status_code == 200 and gw_chat.json()["fast_path_used"] is True, gw_chat.text
        gw_tid = gw_chat.json()["thread_id"]
        gw_thread = httpx.get(
            f"{BACKEND_URL}/api/agent/threads/{gw_tid}",
            headers={"Authorization": f"Bearer {token_a}"},
            timeout=10.0,
        )
        assert gw_thread.status_code == 200 and gw_thread.json()["message_count"] >= 2, gw_thread.text

        gw_sessions = httpx.get(
            f"{BACKEND_URL}/api/agent/sessions",
            headers={"Authorization": f"Bearer {token_a}"},
            timeout=10.0,
        )
        assert gw_sessions.status_code == 200 and any(s["thread_id"] == gw_tid for s in gw_sessions.json()["sessions"]), gw_sessions.text
        gw_msgs = httpx.get(
            f"{BACKEND_URL}/api/agent/sessions/{gw_tid}/messages",
            headers={"Authorization": f"Bearer {token_a}"},
            timeout=10.0,
        )
        assert gw_msgs.status_code == 200 and len(gw_msgs.json()["messages"]) >= 2, gw_msgs.text
        gw_metrics = httpx.get(
            f"{BACKEND_URL}/api/agent/metrics",
            headers={"Authorization": f"Bearer {token_a}"},
            timeout=10.0,
        )
        assert gw_metrics.status_code == 200 and gw_metrics.json()["executions"] >= 1, gw_metrics.text

        async with websockets.connect(f"ws://127.0.0.1:{BACKEND_PORT}/api/ws/agent") as ws:
            import json as _json
            await ws.send(_json.dumps({"type": "auth", "token": token_a}))
            assert _json.loads(await ws.recv())["type"] == "authenticated"
            await ws.send(_json.dumps({"type": "ping"}))
            assert _json.loads(await ws.recv())["type"] == "pong"
            await ws.send(_json.dumps({"message": "hi", "mode": "voice"}))
            assert _json.loads(await ws.recv())["type"] == "status"
            ws_resp = _json.loads(await ws.recv())
            assert ws_resp["type"] == "response" and ws_resp["data"]["fast_path_used"] is True
        print("[PASS] Gateway & Observability: Backend REST + WS /api/ws/agent -> Bow -> MCP -> Backend verified")

        # 6. Performance Test: Sequential (3 calls) vs Coarse-grained plan_booking_context (1 call)
        seq_times = []
        coarse_times = []
        for _ in range(3):
            t0 = time.perf_counter()
            r_s = httpx.get(f"{BACKEND_URL}/api/services", params={"q": "plumbing"}, timeout=10.0)
            r_p = httpx.get(f"{BACKEND_URL}/api/professionals", params={"category": "Plumbing"}, timeout=10.0)
            r_a = httpx.post(
                f"{BOW_URL}/mcp/call",
                headers=bow_headers(token_a),
                json={"tool_name": "get_user_addresses", "arguments": {}},
                timeout=10.0,
            )
            assert r_s.status_code == 200 and r_p.status_code == 200 and r_a.status_code == 200
            seq_times.append((time.perf_counter() - t0) * 1000)

            t1 = time.perf_counter()
            r_c = httpx.post(
                f"{BOW_URL}/mcp/call",
                headers=bow_headers(token_a),
                json={"tool_name": "plan_booking_context", "arguments": {"query": "plumbing"}},
                timeout=10.0,
            )
            assert r_c.status_code == 200
            payload_c = r_c.json()["result"]
            assert "services" in payload_c and "professionals" in payload_c and "saved_addresses" in payload_c
            coarse_times.append((time.perf_counter() - t1) * 1000)

        avg_seq = round(sum(seq_times) / len(seq_times), 2)
        avg_coarse = round(sum(coarse_times) / len(coarse_times), 2)
        print(f"[PASS] Performance: 3-step sequential avg={avg_seq}ms vs single coarse plan_booking_context avg={avg_coarse}ms")

        # Test Backend handles BOW downtime gracefully (503 on /api/agent/chat, 200 on /api/health)
        bow_logs = stop_process(bow_proc)
        bow_proc = None
        be_down = httpx.post(
            f"{BACKEND_URL}/api/agent/chat",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"message": "hi"},
            timeout=10.0,
        )
        assert be_down.status_code == 503, f"Expected 503 when BOW is down, got {be_down.status_code}: {be_down.text}"
        be_h_down = httpx.get(f"{BACKEND_URL}/api/health", timeout=5.0)
        assert be_h_down.status_code == 200 and be_h_down.json()["bow"]["reachable"] is False
        print("[PASS] Operational: Backend stays healthy (200) and degrades gracefully (503) when BOW is down")

    finally:
        if bow_proc is not None:
            bow_logs = stop_process(bow_proc)
        mcp_logs = stop_process(mcp_proc)
        backend_logs = stop_process(backend_proc)

        # Verify no secrets appear in stdout/stderr logs
        combined_logs = bow_logs + "\n" + mcp_logs + "\n" + backend_logs
        assert bow_settings.jwt_secret not in combined_logs, "JWT_SECRET leaked to logs!"
        if bow_settings.service_auth_secret:
            assert bow_settings.service_auth_secret not in combined_logs, "SERVICE_AUTH_SECRET leaked to logs!"
        if bow_settings.logfire_token:
            assert bow_settings.logfire_token not in combined_logs, "LOGFIRE_TOKEN leaked to logs!"
        print("[PASS] Security: No secrets or tokens exposed in service logs")

        # Clean up synthetic test records only, preserving all pre-existing database rows
        with SessionLocal() as db:
            if created_booking_ids:
                db.execute(text("DELETE FROM booking_events WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM notifications WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM bookings WHERE id = ANY(:ids)"), {"ids": created_booking_ids})
            db.execute(text("DELETE FROM conversation_session WHERE user_id = ANY(:uids)"), {"uids": test_user_ids})
            db.execute(text("DELETE FROM checkpoint_writes WHERE thread_id LIKE 'test-user-%'"))
            db.execute(text("DELETE FROM checkpoint_blobs WHERE thread_id LIKE 'test-user-%'"))
            db.execute(text("DELETE FROM checkpoints WHERE thread_id LIKE 'test-user-%'"))
            db.execute(text("DELETE FROM idempotency_records WHERE user_id = ANY(:uids)"), {"uids": test_user_ids})
            db.execute(text("DELETE FROM users WHERE id = ANY(:uids)"), {"uids": test_user_ids})
            db.commit()

            after_users = db.execute(text("SELECT COUNT(*) FROM users")).scalar()
            after_services = db.execute(text("SELECT COUNT(*) FROM services")).scalar()
            after_bookings = db.execute(text("SELECT COUNT(*) FROM bookings")).scalar()
            assert after_users == baseline_users
            assert after_services == baseline_services
            assert after_bookings == baseline_bookings
        print("[PASS] Database Integrity: Pre-existing database rows 100% preserved")


if __name__ == "__main__":
    asyncio.run(run_all_tests())
