import unittest
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_db
from app.core.security import create_access_token
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.models import Booking, BookingShareLink, Service, User, WorkerProfile


class ShareBookingTrackingTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            _seed(db)
            self.customer = User(
                id="share-cust-1",
                name="Priya S",
                email="priya.share@example.test",
                mobile="+919811110001",
                role="customer",
                is_verified=True,
                is_active=True,
            )
            self.other_customer = User(
                id="share-cust-2",
                name="Other Customer",
                email="other.share@example.test",
                mobile="+919811110002",
                role="customer",
                is_verified=True,
                is_active=True,
            )
            self.worker = User(
                id="share-wrk-1",
                name="Arjun K",
                email="arjun.share@example.test",
                mobile="+919811110003",
                role="worker",
                is_verified=True,
                is_active=True,
            )
            self.worker_profile = WorkerProfile(
                user_id=self.worker.id,
                category="Plumbing",
                location="Coimbatore",
                verification_status="Approved",
                is_available=True,
            )
            db.add_all([self.customer, self.other_customer, self.worker, self.worker_profile])
            db.commit()

        def override_get_db():
            with Session(self.engine) as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.customer_id = "share-cust-1"
        self.other_customer_id = "share-cust-2"
        self.worker_id = "share-wrk-1"
        self.cust_headers = {"Authorization": f"Bearer {create_access_token(self.customer_id, 'customer')}"}
        self.other_cust_headers = {"Authorization": f"Bearer {create_access_token(self.other_customer_id, 'customer')}"}
        self.worker_headers = {"Authorization": f"Bearer {create_access_token(self.worker_id, 'worker')}"}

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def _create_booking(self) -> dict:
        res = self.client.post(
            "/api/bookings",
            json={
                "service_id": 2,
                "booking_type": "instant",
                "address": "42A Race Course Road, RS Puram, Coimbatore",
                "latitude": 11.0085,
                "longitude": 76.9558,
            },
            headers=self.cust_headers,
        )
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()

    def test_share_link_lifecycle_live_gps_privacy_and_revocation(self):
        booking = self._create_booking()
        booking_id = booking["id"]
        booking_code = booking["code"]

        # Non-owner and worker cannot mint a share link
        self.assertEqual(self.client.post(f"/api/bookings/{booking_id}/share-link", headers=self.other_cust_headers).status_code, 404)
        self.assertEqual(self.client.post(f"/api/bookings/{booking_id}/share-link", headers=self.worker_headers).status_code, 403)

        # Booking owner generates unpredictable token
        share_res = self.client.post(f"/api/bookings/{booking_id}/share-link", headers=self.cust_headers)
        self.assertEqual(share_res.status_code, 200, share_res.text)
        share_body = share_res.json()
        token = share_body["share_token"]
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(share_body["share_path"], f"/track/{token}")
        self.assertEqual(share_body["deep_link"], f"dailyutility://track/{token}")
        self.assertNotIn(booking_id, token)

        # Public viewer (no auth header) sees Finding Worker status, NO OTP, NO payment, NO exact door number, NO worker
        pub1 = self.client.get(f"/api/track/{token}")
        self.assertEqual(pub1.status_code, 200, pub1.text)
        d1 = pub1.json()
        self.assertEqual(d1["booking_code"], booking_code)
        self.assertEqual(d1["status"], "pending")
        self.assertEqual(d1["service_location"], "RS Puram, Coimbatore")
        self.assertNotIn("42A", d1["service_location"])
        self.assertIsNone(d1["worker"])
        self.assertFalse(d1["tracking_active"])
        for sensitive_key in ("booking_otp", "completion_otp", "customer_mobile", "worker_mobile", "payment_status", "invoice_number", "id"):
            self.assertNotIn(sensitive_key, d1)

        # Worker accepts and starts travelling (on_the_way) + shares live GPS
        self.assertEqual(self.client.post(f"/api/bookings/{booking_id}/accept", headers=self.worker_headers).status_code, 200)
        self.assertEqual(
            self.client.patch(f"/api/bookings/{booking_id}/status", json={"status": "on_the_way"}, headers=self.worker_headers).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/location",
                json={"latitude": 11.0155, "longitude": 76.9612, "accuracy_m": 12.0},
                headers=self.worker_headers,
            ).status_code,
            200,
        )

        # Public shared tracking immediately reflects accepted worker, status on_the_way, live GPS + ETA, without exposing worker phone/UUID
        pub2 = self.client.get(f"/api/track/{token}")
        self.assertEqual(pub2.status_code, 200)
        d2 = pub2.json()
        self.assertEqual(d2["status"], "on_the_way")
        self.assertTrue(d2["tracking_active"])
        self.assertEqual(d2["worker"]["name"], "Arjun K")
        self.assertNotIn("mobile", d2["worker"])
        self.assertNotIn("phone", d2["worker"])
        self.assertNotIn("id", d2["worker"])
        self.assertAlmostEqual(d2["location"]["latitude"], 11.0155, places=4)
        self.assertAlmostEqual(d2["location"]["longitude"], 76.9612, places=4)
        self.assertIsNotNone(d2["location"]["distance_km"])
        self.assertIsNotNone(d2["location"]["eta_minutes"])
        self.assertNotIn("booking_id", d2["location"])

        # WebSocket /api/ws/track/{token} connects publicly & pushes live GPS update without booking_id
        with self.client.websocket_connect(f"/api/ws/track/{token}") as ws:
            initial_msg = ws.receive_json()
            self.assertEqual(initial_msg["type"], "location")
            self.assertNotIn("booking_id", initial_msg["data"])
            self.client.post(
                f"/api/bookings/{booking_id}/location",
                json={"latitude": 11.0102, "longitude": 76.9570, "accuracy_m": 8.0},
                headers=self.worker_headers,
            )
            pushed = ws.receive_json()
            self.assertEqual(pushed["type"], "location")
            self.assertAlmostEqual(pushed["data"]["latitude"], 11.0102, places=4)
            self.assertNotIn("booking_id", pushed["data"])

        # Worker arrives -> verifies Arrival OTP -> completes service -> live tracking stops automatically
        with Session(self.engine) as db:
            arrival_otp = db.get(Booking, booking_id).booking_otp
        self.assertEqual(self.client.patch(f"/api/bookings/{booking_id}/status", json={"status": "arrived"}, headers=self.worker_headers).status_code, 200)
        self.assertEqual(
            self.client.post(f"/api/bookings/{booking_id}/verify-otp", json={"otp": arrival_otp, "type": "booking"}, headers=self.worker_headers).status_code,
            200,
        )
        self.assertEqual(self.client.patch(f"/api/bookings/{booking_id}/status", json={"status": "completed"}, headers=self.worker_headers).status_code, 200)

        pub3 = self.client.get(f"/api/track/{token}")
        self.assertEqual(pub3.status_code, 200)
        d3 = pub3.json()
        self.assertEqual(d3["status"], "completed")
        self.assertFalse(d3["tracking_active"])
        self.assertIsNone(d3["location"])

        # Regenerate invalidates old token & issues new token
        regen = self.client.post(f"/api/bookings/{booking_id}/share-link", json={"regenerate": True}, headers=self.cust_headers)
        self.assertEqual(regen.status_code, 200)
        new_token = regen.json()["share_token"]
        self.assertNotEqual(new_token, token)
        self.assertEqual(self.client.get(f"/api/track/{token}").status_code, 410)
        self.assertEqual(self.client.get(f"/api/track/{new_token}").status_code, 200)

        # Revoke disables even the regenerated token
        self.assertEqual(self.client.delete(f"/api/bookings/{booking_id}/share-link", headers=self.cust_headers).status_code, 200)
        self.assertEqual(self.client.get(f"/api/track/{new_token}").status_code, 410)

        # Expired token is rejected with 410
        with Session(self.engine) as db:
            expired_row = BookingShareLink(
                booking_id=booking_id,
                created_by=self.customer_id,
                token="expired_share_token_example_123456",
                expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            )
            db.add(expired_row)
            db.commit()
        self.assertEqual(self.client.get("/api/track/expired_share_token_example_123456").status_code, 410)
