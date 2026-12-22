import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_db
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.models import OtpCode, User, WorkerProfile


class WorkerRegistrationOtpTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            _seed(db)

        def override_get_db():
            with Session(self.engine) as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def _send_and_capture_otp(self, mobile: str) -> str:
        sent_codes: list[str] = []

        def fake_sms(_mobile: str, code: str) -> None:
            sent_codes.append(code)

        with patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=fake_sms):
            res = self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "register"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(len(sent_codes), 1)
        return sent_codes[0]

    def test_valid_otp_verifies_and_creates_worker_and_blocks_reuse(self):
        mobile = "+919876500001"
        code = self._send_and_capture_otp(mobile)

        # Cannot register before OTP verify step completes
        unverified_attempt = self.client.post("/api/auth/register", json={
            "mobile": mobile, "purpose": "register", "otp": code,
            "name": "Suresh K", "email": "suresh@example.test", "role": "worker",
            "category": "Plumbing", "categories": ["Plumbing"],
        })
        self.assertEqual(unverified_attempt.status_code, 400)
        self.assertIn("Verify your mobile number", unverified_attempt.json()["detail"])

        # Step 3 verification succeeds
        verify_res = self.client.post("/api/auth/otp/verify", json={
            "mobile": mobile, "purpose": "register", "otp": code,
        })
        self.assertEqual(verify_res.status_code, 200)
        self.assertTrue(verify_res.json()["verified"])

        # Registration succeeds once verified (no password required)
        reg_res = self.client.post("/api/auth/register", json={
            "mobile": "+91 98765-00001", "purpose": "register", "otp": code,
            "name": "Suresh K", "email": "suresh@example.test", "role": "worker",
            "category": "Plumbing", "categories": ["Plumbing", "Electrical"],
        })
        self.assertEqual(reg_res.status_code, 201, reg_res.text)
        body = reg_res.json()
        self.assertTrue(body["access_token"])
        self.assertEqual(body["user"]["role"], "worker")
        self.assertTrue(body["user"]["is_verified"])

        with Session(self.engine) as db:
            workers = db.scalars(select(User).where(User.mobile == mobile)).all()
            self.assertEqual(len(workers), 1)
            self.assertIsNone(workers[0].password_hash)
            self.assertIsNotNone(db.scalar(select(WorkerProfile).where(WorkerProfile.user_id == workers[0].id)))

        # Duplicate mobile registration cannot send another register OTP or overwrite existing worker
        dup_send = self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "register"})
        self.assertEqual(dup_send.status_code, 409)

        # Duplicate / replay submission cannot create a second account or reuse OTP
        dup_verify = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": code})
        self.assertEqual(dup_verify.status_code, 400)

    def test_invalid_otp_and_attempt_limit_blocks_registration(self):
        mobile = "+919876500002"
        self._send_and_capture_otp(mobile)

        for _ in range(5):
            bad = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": "999999"})
            self.assertEqual(bad.status_code, 400)

        locked = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": "999999"})
        self.assertEqual(locked.status_code, 429)

        with Session(self.engine) as db:
            self.assertIsNone(db.scalar(select(User).where(User.mobile == mobile)))

    def test_expired_otp_is_rejected(self):
        mobile = "+919876500003"
        code = self._send_and_capture_otp(mobile)

        with Session(self.engine) as db:
            row = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile))
            row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()

        res = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": code})
        self.assertEqual(res.status_code, 400)
        self.assertIn("expired", res.json()["detail"].lower())

        with Session(self.engine) as db:
            self.assertIsNone(db.scalar(select(User).where(User.mobile == mobile)))

    def test_resend_otp_enforces_cooldown_and_invalidates_previous_code(self):
        mobile = "+919876500004"
        first_code = self._send_and_capture_otp(mobile)

        # Immediate resend triggers cooldown 429
        too_soon = self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "register"})
        self.assertEqual(too_soon.status_code, 429)

        # Advance past cooldown and resend
        with Session(self.engine) as db:
            row = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile))
            row.created_at = datetime.now(timezone.utc) - timedelta(seconds=60)
            db.commit()

        second_code = self._send_and_capture_otp(mobile)

        # Even if first_code happened to differ, previous OTP row is consumed & rejected
        if first_code != second_code:
            old_verify = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": first_code})
            self.assertEqual(old_verify.status_code, 400)

        new_verify = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": second_code})
        self.assertEqual(new_verify.status_code, 200)
        self.assertTrue(new_verify.json()["verified"])

        reg = self.client.post("/api/auth/register", json={
            "mobile": mobile, "purpose": "register", "otp": second_code,
            "name": "Meena R", "email": "meena@example.test", "role": "worker",
            "category": "Electrical", "categories": ["Electrical"],
        })
        self.assertEqual(reg.status_code, 201)

    def test_passwordless_customer_register_and_otp_login_for_customer_and_worker(self):
        cust_mobile = "+919876500010"
        reg_code = self._send_and_capture_otp(cust_mobile)
        self.assertEqual(
            self.client.post("/api/auth/otp/verify", json={"mobile": cust_mobile, "purpose": "register", "otp": reg_code}).status_code,
            200,
        )
        cust_reg = self.client.post("/api/auth/register", json={
            "mobile": cust_mobile,
            "purpose": "register",
            "otp": reg_code,
            "name": "Kavya N",
            "email": "kavya@example.test",
            "role": "customer",
            "location": "RS Puram, Coimbatore",
        })
        self.assertEqual(cust_reg.status_code, 201, cust_reg.text)
        self.assertEqual(cust_reg.json()["user"]["role"], "customer")

        # Password login is rejected even for seeded test accounts
        pwd_attempt = self.client.post("/api/auth/login", json={
            "email_or_id": "kavya@example.test",
            "password": "AnyPassword123!",
            "role": "customer",
        })
        self.assertEqual(pwd_attempt.status_code, 401)

        # Admin accounts cannot use mobile OTP login
        admin_otp = self.client.post("/api/auth/otp/send", json={"mobile": "+919999999999", "purpose": "login"})
        self.assertEqual(admin_otp.status_code, 403)

        # Existing customer and worker accounts log in via mobile OTP and resolve exact role
        for expected_role, target_mobile in [
            ("customer", cust_mobile),
            ("worker", "+919999999992"),
        ]:
            sent: list[str] = []
            with patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, c: sent.append(c)):
                send_res = self.client.post("/api/auth/otp/send", json={"mobile": target_mobile, "purpose": "login"})
            self.assertEqual(send_res.status_code, 200, send_res.text)
            self.assertEqual(len(sent), 1)
            login_res = self.client.post("/api/auth/login/otp", json={
                "mobile": target_mobile,
                "purpose": "login",
                "otp": sent[0],
            })
            self.assertEqual(login_res.status_code, 200, login_res.text)
            self.assertEqual(login_res.json()["user"]["role"], expected_role)
            self.assertTrue(login_res.json()["access_token"])

            # OTP reuse fails
            replay = self.client.post("/api/auth/login/otp", json={
                "mobile": target_mobile,
                "purpose": "login",
                "otp": sent[0],
            })
            self.assertEqual(replay.status_code, 400)

    def test_otp_send_burst_rate_limit_blocks_after_five_requests_in_window(self):
        mobile = "+919876500022"
        for i in range(5):
            with Session(self.engine) as db:
                row = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile).order_by(OtpCode.created_at.desc()))
                if row:
                    row.created_at = datetime.now(timezone.utc) - timedelta(seconds=60)
                    db.commit()
            self._send_and_capture_otp(mobile)
        with Session(self.engine) as db:
            row = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile).order_by(OtpCode.created_at.desc()))
            row.created_at = datetime.now(timezone.utc) - timedelta(seconds=60)
            db.commit()
        blocked = self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "register"})
        self.assertEqual(blocked.status_code, 429)
