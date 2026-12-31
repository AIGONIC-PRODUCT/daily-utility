import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_db
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.schemas import OtpSendRequest, UserLocationUpdate, WorkerLeaveCreate


class ValidationAndLocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(cls.engine)
        with Session(cls.engine) as db:
            _seed(db)

        def override_get_db():
            with Session(cls.engine) as session:
                yield session

        cls._prev_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        if cls._prev_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = cls._prev_override
        cls.engine.dispose()

    def test_e164_phone_validation(self):
        self.assertEqual(OtpSendRequest(mobile="+91 98765-43210", purpose="login").mobile, "+919876543210")
        self.assertEqual(OtpSendRequest(mobile="9876543210", purpose="login").mobile, "+919876543210")
        self.assertEqual(OtpSendRequest(mobile="+14155550199", purpose="register").mobile, "+14155550199")
        for bad in ("1234567890", "+911234567890", "+91999", "+0123456789", "+91abcdef1234"):
            with self.assertRaises(ValidationError, msg=bad):
                OtpSendRequest(mobile=bad, purpose="login")

    def test_location_and_leave_date_validation(self):
        loc = UserLocationUpdate(latitude=11.0168, longitude=76.9558, address="  RS Puram, Coimbatore  ")
        self.assertEqual(loc.address, "RS Puram, Coimbatore")
        with self.assertRaises(ValidationError):
            UserLocationUpdate(latitude=11.0, longitude=None, address="Coimbatore")
        with self.assertRaises(ValidationError):
            UserLocationUpdate(latitude=95.0, longitude=76.0, address="Invalid")
        now = datetime.now(timezone.utc)
        with self.assertRaises(ValidationError):
            WorkerLeaveCreate(start_date=now + timedelta(days=2), end_date=now)

    def test_persistent_user_location_lifecycle(self):
        from unittest.mock import patch

        mobile = "+919876500123"
        sent_otps: list[str] = []
        with patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, c: sent_otps.append(c)):
            send_res = self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "register"})
        self.assertEqual(send_res.status_code, 200, send_res.text)
        code = sent_otps[0]
        verify_res = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": code})
        self.assertEqual(verify_res.status_code, 200, verify_res.text)
        reg_res = self.client.post(
            "/api/auth/register",
            json={"mobile": mobile, "purpose": "register", "otp": code, "name": "Location Tester", "role": "customer"},
        )
        self.assertEqual(reg_res.status_code, 201, reg_res.text)
        token = reg_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        saved = self.client.put(
            "/api/profile/location",
            headers=headers,
            json={"latitude": 11.0168445, "longitude": 76.9558321, "address": "RS Puram, Coimbatore"},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        body = saved.json()
        self.assertEqual(body["address"], "RS Puram, Coimbatore")
        self.assertAlmostEqual(body["latitude"], 11.0168445, places=5)
        self.assertIsNotNone(body["updated_at"])

        me = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["saved_location"]["address"], "RS Puram, Coimbatore")

        fetched = self.client.get("/api/profile/location", headers=headers)
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["address"], "RS Puram, Coimbatore")

        deleted = self.client.delete("/api/profile/location", headers=headers)
        self.assertEqual(deleted.status_code, 204)
        self.assertIsNone(self.client.get("/api/profile/location", headers=headers).json())


if __name__ == "__main__":
    unittest.main()
