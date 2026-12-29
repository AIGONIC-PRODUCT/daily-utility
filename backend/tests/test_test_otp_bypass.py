from datetime import timedelta
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.phone import normalize_mobile_number
from app.core.security import decode_access_token
from app.core.security_rate_limit import reset_in_memory_rate_limits
from app.db.session import Base, get_db
from app.main import app
from app.models import OtpCode, User, now_utc

TEST_NUMBERS_ENV = "9999999991,9999999992"
TEST_OTP_VALUE = "000000"


class TestOtpBypassTests(unittest.TestCase):
    def setUp(self):
        reset_in_memory_rate_limits()
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.TestingSession = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)
        Base.metadata.create_all(bind=self.engine)

        def override_get_db():
            db = self.TestingSession()
            try:
                yield db
            finally:
                db.close()

        self._prev_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        if self._prev_override is not None:
            app.dependency_overrides[get_db] = self._prev_override
        else:
            app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def _ensure_user(self, mobile: str, role: str, name: str):
        with self.TestingSession() as db:
            if not db.scalar(select(User.id).where(User.mobile == mobile)):
                db.add(User(name=name, mobile=mobile, role=role, is_verified=True, is_active=True))
                db.commit()

    def test_both_allowlisted_accounts_login_with_correct_roles_without_sms(self):
        self._ensure_user("+919999999991", "customer", "Test Customer")
        self._ensure_user("+919999999992", "worker", "Test Worker")

        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
             patch("app.endpoint.v1.auth.router._send_otp_sms") as sms_mock:
            self.assertEqual(
                settings.active_test_otp_numbers,
                frozenset({"+919999999991", "+919999999992"}),
            )
            for mobile, expected_role in (("+919999999991", "customer"), ("+919999999992", "worker")):
                send_res = self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "login"})
                self.assertEqual(send_res.status_code, 200, send_res.text)
                self.assertNotIn(TEST_OTP_VALUE, send_res.text)

                login_res = self.client.post("/api/auth/login/otp", json={
                    "mobile": mobile,
                    "purpose": "login",
                    "otp": TEST_OTP_VALUE,
                })
                self.assertEqual(login_res.status_code, 200, login_res.text)
                self.assertTrue(login_res.json().get("access_token"))
                self.assertEqual(login_res.json()["user"]["role"], expected_role)

                # One-time-use protection: OTP cannot be reused after verification
                replay_res = self.client.post("/api/auth/login/otp", json={
                    "mobile": mobile,
                    "purpose": "login",
                    "otp": TEST_OTP_VALUE,
                })
                self.assertEqual(replay_res.status_code, 400)
            sms_mock.assert_not_called()

    def test_allowlisted_registration_flow_and_duplicate_mobile_block(self):
        reg_mobile = "+919999999991"
        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
             patch("app.endpoint.v1.auth.router._send_otp_sms") as sms_mock:
            send_res = self.client.post("/api/auth/otp/send", json={"mobile": reg_mobile, "purpose": "register"})
            self.assertEqual(send_res.status_code, 200, send_res.text)
            sms_mock.assert_not_called()

            verify_res = self.client.post("/api/auth/otp/verify", json={
                "mobile": reg_mobile,
                "purpose": "register",
                "otp": TEST_OTP_VALUE,
            })
            self.assertEqual(verify_res.status_code, 200, verify_res.text)
            self.assertTrue(verify_res.json().get("verified"))

            reg_res = self.client.post("/api/auth/register", json={
                "mobile": reg_mobile,
                "purpose": "register",
                "otp": TEST_OTP_VALUE,
                "name": "Dev Test Customer",
                "role": "customer",
            })
            self.assertEqual(reg_res.status_code, 201, reg_res.text)
            self.assertTrue(reg_res.json().get("access_token"))
            self.assertEqual(reg_res.json()["user"]["role"], "customer")

            # Duplicate mobile registration blocked
            dup_send = self.client.post("/api/auth/otp/send", json={"mobile": reg_mobile, "purpose": "register"})
            self.assertEqual(dup_send.status_code, 409)

    def test_allowlisted_number_rejects_incorrect_otp(self):
        mobile = "+919999999991"
        self._ensure_user(mobile, "customer", "Test Customer")
        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
             patch("app.endpoint.v1.auth.router._send_otp_sms") as sms_mock:
            self.assertEqual(self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "login"}).status_code, 200)
            sms_mock.assert_not_called()
            bad = self.client.post("/api/auth/login/otp", json={"mobile": mobile, "purpose": "login", "otp": "123456"})
            self.assertEqual(bad.status_code, 400)

    def test_non_allowlisted_number_rejects_test_otp_and_sends_real_sms(self):
        other_mobile = "+919876511199"
        sent: list[str] = []
        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
             patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, code: sent.append(code)):
            self.assertEqual(self.client.post("/api/auth/otp/send", json={"mobile": other_mobile, "purpose": "register"}).status_code, 200)
            self.assertEqual(len(sent), 1)
            if sent[0] != TEST_OTP_VALUE:
                rejected = self.client.post("/api/auth/otp/verify", json={
                    "mobile": other_mobile,
                    "purpose": "register",
                    "otp": TEST_OTP_VALUE,
                })
                self.assertEqual(rejected.status_code, 400)
            real_ok = self.client.post("/api/auth/otp/verify", json={
                "mobile": other_mobile,
                "purpose": "register",
                "otp": sent[0],
            })
            self.assertEqual(real_ok.status_code, 200)

    def test_different_country_code_same_last_10_digits_rejected(self):
        us_like = "+19999999991"
        sent: list[str] = []
        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
             patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, code: sent.append(code)):
            self.assertFalse(settings.is_test_otp_mobile(us_like))
            self.assertTrue(settings.is_test_otp_mobile("+919999999991"))
            self.assertEqual(self.client.post("/api/auth/otp/send", json={"mobile": us_like, "purpose": "register"}).status_code, 200)
            self.assertEqual(len(sent), 1)
            if sent[0] != TEST_OTP_VALUE:
                bad = self.client.post("/api/auth/otp/verify", json={
                    "mobile": us_like,
                    "purpose": "register",
                    "otp": TEST_OTP_VALUE,
                })
                self.assertEqual(bad.status_code, 400)

    def test_production_and_staging_reject_test_otp_even_for_allowlisted_number(self):
        mobile = "+919999999991"
        for env in ("production", "staging"):
            from app.models import OtpCode
            with self.TestingSession() as db:
                db.query(OtpCode).delete()
                db.commit()
            sent: list[str] = []
            with patch.object(settings, "app_env", env), \
                 patch.object(settings, "test_otp", TEST_OTP_VALUE), \
                 patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
                 patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, code: sent.append(code)):
                self.assertIsNone(settings.active_test_otp)
                self.assertFalse(settings.is_test_otp_mobile(mobile))
                self.assertEqual(self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "register"}).status_code, 200)
                self.assertEqual(len(sent), 1)
                if sent[0] != TEST_OTP_VALUE:
                    self.assertEqual(self.client.post("/api/auth/otp/verify", json={
                        "mobile": mobile,
                        "purpose": "register",
                        "otp": TEST_OTP_VALUE,
                    }).status_code, 400)

    def test_auth_config_does_not_expose_test_otp_or_numbers(self):
        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV):
            res = self.client.get("/api/auth/config")
            self.assertEqual(res.status_code, 200)
            self.assertNotIn(TEST_OTP_VALUE, res.text)
            self.assertNotIn("9999999991", res.text)
            self.assertNotIn("9999999992", res.text)
            self.assertNotIn("test_otp", res.text.lower())

    def test_indian_mobile_normalization_and_cross_format_login_jwt(self):
        # Unit check shared normalizer across all Indian variants & invalid inputs
        for raw in ("9999999991", "919999999991", "+919999999991", "+91 99999-99991", "99999 99991"):
            self.assertEqual(normalize_mobile_number(raw), "+919999999991")
        for raw in ("9999999992", "919999999992", "+919999999992"):
            self.assertEqual(normalize_mobile_number(raw), "+919999999992")
        self.assertEqual(normalize_mobile_number("+19999999991"), "+19999999991")
        for bad_raw in ("", "12345", "1234567890", "+911234567890", "911234567890"):
            with self.assertRaises(ValueError):
                normalize_mobile_number(bad_raw)

        self._ensure_user("+919999999991", "customer", "Test Customer")
        self._ensure_user("+919999999992", "worker", "Test Worker")

        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
             patch("app.endpoint.v1.auth.router._send_otp_sms") as sms_mock:
            cases = (
                ("9999999991", "+919999999991", "customer"),
                ("919999999991", "9999999991", "customer"),
                ("+919999999992", "9999999992", "worker"),
                ("9999999992", "919999999992", "worker"),
            )
            for send_mobile, verify_mobile, expected_role in cases:
                with self.TestingSession() as db:
                    db.query(OtpCode).delete()
                    db.commit()
                send_res = self.client.post("/api/auth/otp/send", json={"mobile": send_mobile, "purpose": "login"})
                self.assertEqual(send_res.status_code, 200, send_res.text)
                with self.TestingSession() as db:
                    stored = db.scalar(select(OtpCode).order_by(OtpCode.created_at.desc()).limit(1))
                    self.assertIsNotNone(stored)
                    self.assertEqual(stored.mobile, normalize_mobile_number(send_mobile))
                login_res = self.client.post("/api/auth/login/otp", json={
                    "mobile": verify_mobile,
                    "purpose": "login",
                    "otp": TEST_OTP_VALUE,
                })
                self.assertEqual(login_res.status_code, 200, login_res.text)
                payload = login_res.json()
                self.assertEqual(payload["user"]["role"], expected_role)
                decoded = decode_access_token(payload["access_token"])
                self.assertEqual(decoded["sub"], payload["user"]["id"])
                self.assertEqual(decoded["role"], expected_role)
            sms_mock.assert_not_called()

    def test_expiry_and_attempt_limits_preserved_for_test_accounts(self):
        mobile = "+919999999991"
        self._ensure_user(mobile, "customer", "Test Customer")
        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "test_otp", TEST_OTP_VALUE), \
             patch.object(settings, "test_otp_numbers", TEST_NUMBERS_ENV), \
             patch("app.endpoint.v1.auth.router._send_otp_sms"):
            self.assertEqual(self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "login"}).status_code, 200)
            with self.TestingSession() as db:
                row = db.scalar(select(OtpCode).where(OtpCode.mobile == mobile).limit(1))
                row.expires_at = now_utc() - timedelta(seconds=1)
                db.commit()
            expired = self.client.post("/api/auth/login/otp", json={"mobile": mobile, "purpose": "login", "otp": TEST_OTP_VALUE})
            self.assertEqual(expired.status_code, 400)
            self.assertIn("expired", expired.json()["detail"].lower())

            with self.TestingSession() as db:
                db.query(OtpCode).delete()
                db.commit()
            self.assertEqual(self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "login"}).status_code, 200)
            for _ in range(settings.otp_max_attempts):
                bad = self.client.post("/api/auth/login/otp", json={"mobile": mobile, "purpose": "login", "otp": "111111"})
                self.assertEqual(bad.status_code, 400)
            locked = self.client.post("/api/auth/login/otp", json={"mobile": mobile, "purpose": "login", "otp": TEST_OTP_VALUE})
            self.assertEqual(locked.status_code, 429)


if __name__ == "__main__":
    unittest.main()
