import logging
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.observability import init_sentry, normalize_metric_path, reset_metrics
from app.main import app


class Phase8ObservabilityTests(unittest.TestCase):
    def setUp(self):
        reset_metrics()
        self.client = TestClient(app)

    def tearDown(self):
        reset_metrics()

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

    def test_metric_path_normalization(self):
        self.assertEqual(
            normalize_metric_path("/api/bookings/123e4567-e89b-12d3-a456-426614174000"),
            "/api/bookings/{id}",
        )
        self.assertEqual(normalize_metric_path("/api/services/42"), "/api/services/{id}")
        self.assertEqual(normalize_metric_path("/api/track/secret-share-abc"), "/api/track/{token}")

    def test_prometheus_metrics_and_optional_token_auth(self):
        self.client.get("/api/auth/config")
        res = self.client.get("/metrics")
        self.assertEqual(res.status_code, 200)
        self.assertIn("daily_utility_http_requests_total", res.text)
        self.assertIn('path="/api/auth/config"', res.text)

        with patch.object(settings, "metrics_token", "scrape-secret-123"):
            self.assertEqual(self.client.get("/metrics").status_code, 401)
            ok = self.client.get("/metrics", headers={"Authorization": "Bearer scrape-secret-123"})
            self.assertEqual(ok.status_code, 200)

    def test_sentry_disabled_without_dsn(self):
        with patch.object(settings, "sentry_dsn", ""):
            self.assertFalse(init_sentry())


if __name__ == "__main__":
    unittest.main()
