import logging
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.observability import configure_logfire, normalize_path
from app.main import app


class Phase8ObservabilityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_request_id_and_pii_free_json_log(self):
        with self.assertLogs("daily_utility.access", level=logging.INFO) as captured:
            res = self.client.get(
                "/api/auth/config",
                headers={"Authorization": "Bearer TOP_SECRET_JWT_TOKEN"},
            )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.headers.get("X-Request-ID"))
        joined = "\n".join(captured.output)
        self.assertNotIn("TOP_SECRET_JWT_TOKEN", joined)
        self.assertIn('"path": "/api/auth/config"', joined)

    def test_path_normalization(self):
        self.assertEqual(
            normalize_path("/api/bookings/123e4567-e89b-12d3-a456-426614174000"),
            "/api/bookings/{id}",
        )
        self.assertEqual(normalize_path("/api/services/42"), "/api/services/{id}")
        self.assertEqual(normalize_path("/api/track/secret-share-abc"), "/api/track/{token}")

    def test_prometheus_metrics_endpoint_removed(self):
        self.assertEqual(self.client.get("/metrics").status_code, 404)

    def test_configure_logfire_instruments_backend_when_installed(self):
        fake_logfire = MagicMock()
        with patch.dict("sys.modules", {"logfire": fake_logfire}), \
             patch("app.core.observability._LOGFIRE_CONFIGURED", False), \
             patch.object(settings, "logfire_token", "test-token"), \
             patch.object(settings, "logfire_service_name", "Aigonic-backend"):
            self.assertTrue(configure_logfire(app=MagicMock(), db_engine=MagicMock()))
        fake_logfire.configure.assert_called_once()
        fake_logfire.instrument_httpx.assert_called_once_with(capture_headers=False)
        fake_logfire.instrument_fastapi.assert_called_once()
        fake_logfire.instrument_sqlalchemy.assert_called_once()


if __name__ == "__main__":
    unittest.main()
