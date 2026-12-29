import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security_rate_limit import reset_in_memory_rate_limits
from app.main import app, validate_production_security
from app.services import redis_cache


class Phase4SecurityTests(unittest.TestCase):
    def setUp(self):
        reset_in_memory_rate_limits()
        self.client = TestClient(app)

    def tearDown(self):
        reset_in_memory_rate_limits()

    def test_security_headers_present_and_docs_accessible(self):
        res = self.client.get("/api/auth/config")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(res.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
        self.assertIn("default-src 'none'", res.headers.get("Content-Security-Policy", ""))

        docs = self.client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIsNone(docs.headers.get("Content-Security-Policy"))

    def test_oversized_request_rejected_with_413(self):
        with patch.object(settings, "max_request_body_bytes", 100):
            res = self.client.post(
                "/api/auth/otp/send",
                content=b"x" * 200,
                headers={"Content-Type": "application/json", "Content-Length": "200"},
            )
            self.assertEqual(res.status_code, 413)

    def test_rate_limiter_enforces_tier_and_exempts_health(self):
        with patch.object(settings, "rate_limit_enabled", True), \
             patch.object(settings, "rate_limit_general_per_min", 3), \
             patch.object(redis_cache, "get_redis_client", return_value=None):
            for _ in range(3):
                r = self.client.get("/api/auth/config")
                self.assertEqual(r.status_code, 200)
            blocked = self.client.get("/api/auth/config")
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("Retry-After", blocked.headers)
            self.assertEqual(blocked.headers.get("X-RateLimit-Remaining"), "0")

            # Health endpoint stays exempt even when caller is rate-limited
            health = self.client.get("/api/health?shallow=true")
            self.assertNotEqual(health.status_code, 429)

    def test_production_blocks_default_admin_password(self):
        with patch.object(settings, "app_env", "production"), \
             patch.object(settings, "jwt_secret", "a-very-strong-production-secret-32-bytes-long"), \
             patch.object(settings, "admin_password", "ChangeMe123!"):
            with self.assertRaises(RuntimeError):
                validate_production_security()

    def test_unhandled_exception_handler_does_not_leak_details(self):
        import io
        from contextlib import redirect_stdout
        from app.main import unhandled_exception_handler
        from types import SimpleNamespace
        import asyncio

        fake_req = SimpleNamespace(method="GET", url=SimpleNamespace(path="/api/test"))
        buf = io.StringIO()
        with redirect_stdout(buf):
            resp = asyncio.run(unhandled_exception_handler(fake_req, RuntimeError("SECRET_TOKEN_12345")))
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn("SECRET_TOKEN_12345", resp.body.decode())
        self.assertNotIn("SECRET_TOKEN_12345", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
