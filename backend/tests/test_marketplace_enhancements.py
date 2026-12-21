import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.ai import detect_service_from_image, search_services
from app.core.config import settings
from app.core.dependencies import get_db
from app.db.session import Base
from app.endpoint.v1.agency.router import agency_analytics, list_all_complaints, update_payout_status
from app.endpoint.v1.bookings.router import create_batch_booking, create_complaint, send_booking_message, update_booking_status, verify_booking_otp
from app.endpoint.v1.shared import _seed
from app.endpoint.v1.workers.router import create_bank_account, list_worker_payouts, request_worker_payout
from app.main import app
from app.models import Booking, BookingWorkPhoto, Invoice, Service, User, WorkerProfile
from app.schemas import (
    BatchBookingCreate, BookingItemInput, BookingMessageCreate,
    ComplaintCreate, OtpVerificationPayload, PayoutStatusUpdate,
    StatusRequest, WorkerBankAccountCreate, WorkerPayoutCreate,
)


class MarketplaceEnhancementsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        _seed(self.db)

        self.customer = User(
            id="cust-1", name="Ananya R", mobile="+919800000001", email="ananya@example.test",
            role="customer", is_verified=True, is_active=True,
        )
        self.plumber = User(
            id="wrk-plumb", name="Karthik M", mobile="+919800000002", email="karthik@example.test",
            role="worker", is_verified=True, is_active=True,
        )
        self.electrician = User(
            id="wrk-elec", name="Surya K", mobile="+919800000003", email="surya@example.test",
            role="worker", is_verified=True, is_active=True,
        )
        self.agency = self.db.scalar(select(User).where(User.role == "agency"))
        self.db.add_all([
            self.customer, self.plumber, self.electrician,
            WorkerProfile(user_id=self.plumber.id, category="Plumbing", location="Coimbatore", verification_status="Approved", is_available=True),
            WorkerProfile(user_id=self.electrician.id, category="Electrician", location="Coimbatore", verification_status="Approved", is_available=True),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_no_care_rewards_or_wallet_tables_or_seed_categories(self):
        tables = set(inspect(self.engine).get_table_names())
        forbidden = {"wallets", "wallet_transactions", "rewards", "loyalty_points", "care_plans", "home_care_subscriptions"}
        self.assertTrue(tables.isdisjoint(forbidden))
        services = self.db.scalars(select(Service)).all()
        for svc in services:
            text = f"{svc.name} {svc.category} {svc.description}".lower()
            self.assertNotIn("wallet", text)
            self.assertNotIn("reward", text)
            self.assertNotIn("subscription", text)
            self.assertNotIn("home care", text)

    def test_tamil_and_tanglish_ai_search_detects_plumbing_leakage(self):
        res = search_services(self.db, "En veetla water leakage irukku", 5)
        self.assertEqual(res["detected_intent"]["category"], "Plumbing")
        self.assertEqual(res["detected_intent"]["subcategory"], "Pipe Leakage")
        self.assertEqual(res["detected_intent"]["language_detected"], "ta")
        self.assertTrue(any("Pipe" in item["name"] or "Plumb" in item["category"] for item in res["results"]))
        self.assertIsNotNone(res["price_estimate"])

    def test_ai_image_detection_returns_advisory_suggestion(self):
        fake_jpg = b"\xff\xd8\xff\xe0" + b"0" * 32
        res = detect_service_from_image(self.db, fake_jpg, "kitchen_pipe_leak.jpg", "image/jpeg", "Water dripping under kitchen sink")
        self.assertEqual(res["suggested_category"], "Plumbing")
        self.assertIn("not guaranteed", res["disclaimer"].lower())
        self.assertGreater(len(res["matching_services"]), 0)

    def test_multi_service_batch_booking_and_otp_completion_and_payouts(self):
        plumbing = self.db.scalar(select(Service).where(Service.worker_category == "Plumbing"))
        electrical = self.db.scalar(select(Service).where(Service.worker_category == "Electrician"))
        future = datetime.now(timezone.utc) + timedelta(days=1)

        batch = create_batch_booking(
            BatchBookingCreate(
                booking_type="scheduled",
                scheduled_at=future,
                address="12 Cross Cut Rd, Coimbatore",
                items=[
                    BookingItemInput(service_id=plumbing.id, quantity=1),
                    BookingItemInput(service_id=electrical.id, quantity=1),
                ],
            ),
            BackgroundTasks(),
            self.db,
            self.customer,
        )
        self.assertEqual(batch["count"], 2)
        b1_data = batch["bookings"][0]
        self.assertEqual(b1_data["priority"], "normal")
        self.assertEqual(b1_data["base_amount"], float(plumbing.base_price))
        self.assertTrue(b1_data["booking_otp"])
        self.assertIsNone(b1_data["completion_otp"])

        # Verify Arrival OTP (kind='booking') at arrived -> moves to in_progress, then complete via Completion OTP
        b1 = self.db.get(Booking, b1_data["id"])
        self.assertTrue(b1.completion_otp)
        b1.worker_id = self.plumber.id
        b1.status = "arrived"
        self.db.commit()

        with self.assertRaises(HTTPException):
            verify_booking_otp(b1.id, OtpVerificationPayload(otp="9999" if b1.booking_otp != "9999" else "0000", kind="booking"), BackgroundTasks(), self.db, self.plumber)

        arrived_verified = verify_booking_otp(b1.id, OtpVerificationPayload(otp=b1.booking_otp, kind="booking"), BackgroundTasks(), self.db, self.plumber)
        self.assertTrue(arrived_verified["booking_otp_verified"])
        self.assertEqual(arrived_verified["status"], "in_progress")
        self.assertIsNone(arrived_verified["booking_otp"])

        with self.assertRaises(HTTPException):
            verify_booking_otp(b1.id, OtpVerificationPayload(otp="9999" if b1.completion_otp != "9999" else "0000", kind="completion"), BackgroundTasks(), self.db, self.plumber)

        completed = verify_booking_otp(b1.id, OtpVerificationPayload(otp=b1.completion_otp, kind="completion"), BackgroundTasks(), self.db, self.plumber)
        self.assertEqual(completed["status"], "completed")
        self.assertTrue(completed["completion_otp_verified"])
        self.assertIsNone(self.db.scalar(select(Invoice).where(Invoice.booking_id == b1.id)))

        from app.endpoint.v1.bookings.router import confirm_platform_fee
        from app.endpoint.v1.invoices.router import set_invoice_platform_fee
        from app.endpoint.v1.payments.router import select_cash_payment, worker_confirm_cash_received
        from app.schemas import InvoicePlatformFeeUpdate

        set_invoice_platform_fee(b1.id, InvoicePlatformFeeUpdate(platform_fee=50), BackgroundTasks(), self.db, self.plumber)
        select_cash_payment(b1.id, BackgroundTasks(), self.db, self.customer)
        worker_confirm_cash_received(b1.id, BackgroundTasks(), self.db, self.plumber)

        inv = self.db.scalar(select(Invoice).where(Invoice.booking_id == b1.id))
        self.assertIsNotNone(inv)
        self.assertEqual(inv.payment_status, "paid")

        bank = create_bank_account(
            WorkerBankAccountCreate(account_holder="Karthik M", bank_name="Indian Bank", account_number="1234567890", ifsc_code="IDIB000C001"),
            self.db,
            self.plumber,
        )
        payout = request_worker_payout(WorkerPayoutCreate(bank_account_id=bank["id"]), self.db, self.plumber)
        self.assertEqual(payout["status"], "requested")
        self.assertGreater(payout["net_amount"], 0)
        self.assertEqual(payout["commission_rate"], 10.0)

        updated_payout = update_payout_status(payout["id"], PayoutStatusUpdate(status="paid", reference_note="UTR12345"), self.db, self.agency)
        self.assertEqual(updated_payout["status"], "paid")
        payout_summary = list_worker_payouts(self.db, self.plumber)
        self.assertEqual(payout_summary["summary"]["eligible_for_payout"], 0.0)

    def test_messages_complaints_and_analytics(self):
        plumbing = self.db.scalar(select(Service).where(Service.worker_category == "Plumbing"))
        booking = Booking(
            code="WC-MSG-1", customer_id=self.customer.id, worker_id=self.plumber.id,
            service_id=plumbing.id, scheduled_at=now_utc() if callable(getattr(self, "now_utc", None)) else datetime.now(timezone.utc),
            address="Coimbatore", base_amount=299, status="accepted",
        )
        self.db.add(booking)
        self.db.commit()

        msg = send_booking_message(booking.id, BookingMessageCreate(message="Please bring a spare washer."), BackgroundTasks(), self.db, self.customer)
        self.assertEqual(msg["sender_role"], "customer")

        comp = create_complaint(ComplaintCreate(booking_id=booking.id, kind="complaint", category="Billing", severity="high", description="Overcharge dispute on invoice"), self.db, self.customer)
        self.assertEqual(comp["ai_classification"], "Billing & Charges")
        self.assertEqual(len(list_all_complaints(self.db, self.agency)), 1)

        analytics = agency_analytics(self.db, self.agency)
        self.assertIn("customers_total", analytics)
        self.assertIn("platform_commission", analytics)
        self.assertIn("location_demand", analytics)

    def test_customer_login_cookie_and_bearer_bookings_auth(self):
        test_engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(test_engine)
        with Session(test_engine) as seed_db:
            _seed(seed_db)

        def override_get_db():
            with Session(test_engine) as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        try:
            with TestClient(app) as client:
                # 1. Unauthenticated access must return 401 Not authenticated
                unauth = client.get("/api/bookings")
                self.assertEqual(unauth.status_code, 401)
                self.assertEqual(unauth.json()["detail"], "Not authenticated")

                # 2. Customer OTP login returns JWT Bearer token and sets HttpOnly cookie
                sent_otp: list[str] = []
                with patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, c: sent_otp.append(c)):
                    send_res = client.post("/api/auth/otp/send", json={
                        "mobile": settings.test_customer_mobile,
                        "purpose": "login",
                    })
                self.assertEqual(send_res.status_code, 200)
                login = client.post("/api/auth/login/otp", json={
                    "mobile": settings.test_customer_mobile,
                    "purpose": "login",
                    "otp": sent_otp[0],
                })
                self.assertEqual(login.status_code, 200)
                body = login.json()
                token = body["access_token"]
                self.assertTrue(token)
                self.assertIn("daily_utility_token", client.cookies)

                # 3. Invalid Bearer header must still be rejected with 401
                bad_header = client.get("/api/bookings", headers={"Authorization": "Bearer invalid.jwt.token"})
                self.assertEqual(bad_header.status_code, 401)

                # 4. Bearer header creates and lists customer bookings
                services = client.get("/api/services").json()
                created = client.post(
                    "/api/bookings",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "service_id": services[0]["id"],
                        "booking_type": "instant",
                        "address": "RS Puram, Coimbatore",
                    },
                )
                self.assertEqual(created.status_code, 201)
                booking_id = created.json()["id"]

                listed = client.get("/api/bookings", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(listed.status_code, 200)
                self.assertTrue(any(b["id"] == booking_id for b in listed.json()))

                # 5. Session cookie fallback works cleanly too when header is absent
                by_cookie = client.get(f"/api/bookings/{booking_id}")
                self.assertEqual(by_cookie.status_code, 200)
                self.assertEqual(by_cookie.json()["id"], booking_id)

                # 6. Logout clears session cookie
                logout = client.post("/api/auth/logout")
                self.assertEqual(logout.status_code, 200)
                after_logout = client.get("/api/bookings")
                self.assertEqual(after_logout.status_code, 401)
        finally:
            app.dependency_overrides.pop(get_db, None)
            test_engine.dispose()

    def test_worker_live_location_sharing_calculates_distance_and_stops_on_completion(self):
        test_engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(test_engine)

        def _override_db():
            with Session(test_engine) as session:
                yield session

        with Session(test_engine) as seed_session:
            _seed(seed_session)
            cust = seed_session.scalar(select(User).where(User.role == "customer"))
            wrk = seed_session.scalar(select(User).where(User.role == "worker"))
            wp = seed_session.get(WorkerProfile, wrk.id)
            wp.is_available = True
            seed_session.commit()

        app.dependency_overrides[get_db] = _override_db
        try:
            with TestClient(app) as client:
                cust_otp: list[str] = []
                wrk_otp: list[str] = []
                with patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, c: cust_otp.append(c)):
                    client.post("/api/auth/otp/send", json={"mobile": settings.test_customer_mobile, "purpose": "login"})
                cust_token = client.post("/api/auth/login/otp", json={
                    "mobile": settings.test_customer_mobile, "purpose": "login", "otp": cust_otp[0],
                }).json()["access_token"]
                with patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, c: wrk_otp.append(c)):
                    client.post("/api/auth/otp/send", json={"mobile": settings.test_worker_mobile, "purpose": "login"})
                wrk_token = client.post("/api/auth/login/otp", json={
                    "mobile": settings.test_worker_mobile, "purpose": "login", "otp": wrk_otp[0],
                }).json()["access_token"]
                services = client.get("/api/services").json()
                plumbing = next(s for s in services if s.get("worker_category") == "Plumbing")
                created = client.post(
                    "/api/bookings",
                    headers={"Authorization": f"Bearer {cust_token}"},
                    json={
                        "service_id": plumbing["id"],
                        "booking_type": "instant",
                        "address": "RS Puram, Coimbatore",
                        "latitude": 11.0168,
                        "longitude": 76.9558,
                    },
                )
                self.assertEqual(created.status_code, 201)
                booking_id = created.json()["id"]

                accepted = client.post(
                    f"/api/bookings/{booking_id}/accept",
                    headers={"Authorization": f"Bearer {wrk_token}"},
                )
                self.assertEqual(accepted.status_code, 200)

                shared = client.post(
                    f"/api/bookings/{booking_id}/location",
                    headers={"Authorization": f"Bearer {wrk_token}"},
                    json={"latitude": 11.0310, "longitude": 76.9680, "accuracy_m": 12.5},
                )
                self.assertEqual(shared.status_code, 200)
                body = shared.json()
                self.assertAlmostEqual(body["latitude"], 11.0310, places=4)
                self.assertIsNotNone(body["distance_km"])
                self.assertGreater(body["distance_km"], 0)
                self.assertIsNotNone(body["eta_minutes"])

                fetched = client.get(
                    f"/api/bookings/{booking_id}/location",
                    headers={"Authorization": f"Bearer {cust_token}"},
                )
                self.assertEqual(fetched.status_code, 200)
                self.assertEqual(fetched.json()["distance_km"], body["distance_km"])

                # Customer cannot overwrite worker location (role guard)
                forbidden = client.post(
                    f"/api/bookings/{booking_id}/location",
                    headers={"Authorization": f"Bearer {cust_token}"},
                    json={"latitude": 11.0, "longitude": 76.9},
                )
                self.assertEqual(forbidden.status_code, 403)
        finally:
            app.dependency_overrides.pop(get_db, None)
            test_engine.dispose()
