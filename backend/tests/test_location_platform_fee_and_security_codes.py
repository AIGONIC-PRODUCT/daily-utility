import unittest

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.dependencies import get_db
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.models import Booking, BookingEvent, BookingLocation, Invoice, Service, User, WorkerProfile


class LocationPlatformFeeSecurityCodesTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)

        def override_get_db():
            with Session(self.engine) as session:
                yield session

        with Session(self.engine) as db:
            _seed(db)
            worker = db.scalar(select(User).where(User.email == settings.test_worker_email))
            wp = db.get(WorkerProfile, worker.id)
            wp.is_available = True

            other_worker = User(
                id="wrk-other",
                name="Other Plumber",
                email="other.worker@workerconnect.local",
                mobile="+919800000099",
                role="worker",
                is_verified=True,
                is_active=True,
            )
            db.add(other_worker)
            db.flush()
            db.add(WorkerProfile(
                user_id=other_worker.id,
                category="Plumbing",
                location="Coimbatore",
                verification_status="Approved",
                is_available=True,
            ))
            db.commit()

        with Session(self.engine) as db:
            cust_id = db.scalar(select(User.id).where(User.email == settings.test_customer_email))
            wrk_id = db.scalar(select(User.id).where(User.email == settings.test_worker_email))

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        from app.core.security import create_access_token
        self.cust_token = create_access_token(cust_id, "customer")
        self.wrk_token = create_access_token(wrk_id, "worker")
        self.other_wrk_token = create_access_token("wrk-other", "worker")

        services = self.client.get("/api/services").json()
        self.plumbing = next(s for s in services if s.get("worker_category") == "Plumbing")

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def _create_and_accept_booking(self) -> str:
        created = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={
                "service_id": self.plumbing["id"],
                "booking_type": "instant",
                "address": "RS Puram, Coimbatore",
                "latitude": 11.0168,
                "longitude": 76.9558,
            },
        )
        self.assertEqual(created.status_code, 201)
        booking_id = created.json()["id"]
        accepted = self.client.post(
            f"/api/bookings/{booking_id}/accept",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        )
        self.assertEqual(accepted.status_code, 200)
        return booking_id

    def test_live_location_sharing_updates_stops_and_guards(self):
        booking_id = self._create_and_accept_booking()

        # Unauthenticated rejected (fresh client with no session cookie)
        with TestClient(app) as anon_client:
            unauth = anon_client.post(
                f"/api/bookings/{booking_id}/location",
                json={"latitude": 11.02, "longitude": 76.96},
            )
            self.assertEqual(unauth.status_code, 401)

        # Other worker cannot share or read location
        other_post = self.client.post(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.other_wrk_token}"},
            json={"latitude": 11.02, "longitude": 76.96},
        )
        self.assertEqual(other_post.status_code, 404)
        other_get = self.client.get(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.other_wrk_token}"},
        )
        self.assertEqual(other_get.status_code, 404)

        # Incorrect booking ID -> 404
        missing = self.client.post(
            "/api/bookings/nonexistent-id/location",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"latitude": 11.02, "longitude": 76.96},
        )
        self.assertEqual(missing.status_code, 404)

        # Desktop IP geolocation accuracy_m > 100k is accepted
        first = self.client.post(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"latitude": 11.025, "longitude": 76.961, "accuracy_m": 250000},
        )
        self.assertEqual(first.status_code, 200)
        self.assertAlmostEqual(first.json()["latitude"], 11.025, places=4)

        # Continuous location update moves coordinates
        second = self.client.post(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"latitude": 11.020, "longitude": 76.959, "accuracy_m": 15.0},
        )
        self.assertEqual(second.status_code, 200)
        cust_view = self.client.get(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(cust_view.status_code, 200)
        self.assertAlmostEqual(cust_view.json()["latitude"], 11.020, places=4)

        # Explicit stop sharing clears location
        stopped = self.client.delete(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        )
        self.assertEqual(stopped.status_code, 200)
        self.assertIsNone(stopped.json()["location"])
        after_stop = self.client.get(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(after_stop.status_code, 200)
        self.assertIsNone(after_stop.json()["location"])

        # Progress through Arrival OTP and completion and ensure location sharing is rejected afterwards
        for next_status in ("on_the_way", "arrived"):
            res = self.client.patch(
                f"/api/bookings/{booking_id}/status",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"status": next_status},
            )
            self.assertEqual(res.status_code, 200)
        cust_booking = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        verified = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": cust_booking["booking_otp"], "kind": "booking"},
        )
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.json()["status"], "in_progress")
        self.client.post(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"latitude": 11.017, "longitude": 76.956},
        )
        completed = self.client.patch(
            f"/api/bookings/{booking_id}/status",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"status": "completed"},
        )
        self.assertEqual(completed.status_code, 200)

        with Session(self.engine) as db:
            self.assertIsNone(db.get(BookingLocation, booking_id))

        blocked_after = self.client.post(
            f"/api/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"latitude": 11.017, "longitude": 76.956},
        )
        self.assertEqual(blocked_after.status_code, 409)

    def test_manual_platform_fee_entry_and_invoice_update(self):
        booking_id = self._create_and_accept_booking()
        cust_booking = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        for next_status in ("on_the_way", "arrived"):
            self.assertEqual(
                self.client.patch(
                    f"/api/bookings/{booking_id}/status",
                    headers={"Authorization": f"Bearer {self.wrk_token}"},
                    json={"status": next_status},
                ).status_code,
                200,
            )
        verified = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": cust_booking["booking_otp"], "kind": "booking"},
        )
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.json()["status"], "in_progress")

        with Session(self.engine) as db:
            admin_user = db.scalar(select(User).where(User.role == "agency"))
            if not admin_user:
                admin_user = User(
                    id="agency-admin-test",
                    name="Agency Admin",
                    email="agency.test@workerconnect.local",
                    mobile="+919800000100",
                    role="agency",
                    is_verified=True,
                    is_active=True,
                )
                db.add(admin_user)
                db.commit()
            admin_id = admin_user.id
        from app.core.security import create_access_token
        agency_token = create_access_token(admin_id, "agency")

        # Cannot set platform fee before completion
        early = self.client.patch(
            f"/api/invoices/{booking_id}/platform-fee",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"platform_fee": 50},
        )
        self.assertEqual(early.status_code, 409)

        # Mark as Complete -> completed_at populated from event, payment unpaid, final invoice must NOT exist yet
        completed_res = self.client.patch(
            f"/api/bookings/{booking_id}/status",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"status": "completed"},
        )
        self.assertEqual(completed_res.status_code, 200)
        completed_body = completed_res.json()
        self.assertEqual(completed_body["status"], "completed")
        self.assertIsNotNone(completed_body["completed_at"])
        self.assertEqual(completed_body["payment_status"], "not_initiated")
        self.assertEqual(completed_body["invoice_status"], "not_generated")
        self.assertIsNone(completed_body["invoice_number"])
        self.assertEqual(
            self.client.get(
                f"/api/invoices/{booking_id}",
                headers={"Authorization": f"Bearer {self.cust_token}"},
            ).status_code,
            404,
        )

        # Decimal, negative, and alphabetic inputs rejected
        for bad_fee in (100.50, "100.50", -100, "abc", "50.25"):
            bad = self.client.patch(
                f"/api/invoices/{booking_id}/platform-fee",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"platform_fee": bad_fee},
            )
            self.assertEqual(bad.status_code, 422, f"Expected 422 for {bad_fee!r}, got {bad.status_code}: {bad.text}")

        # Admin (agency), customer, and unassigned worker cannot enter or modify platform fee
        self.assertEqual(
            self.client.patch(
                f"/api/invoices/{booking_id}/platform-fee",
                headers={"Authorization": f"Bearer {agency_token}"},
                json={"platform_fee": 50},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/invoices/{booking_id}/platform-fee",
                headers={"Authorization": f"Bearer {self.cust_token}"},
                json={"platform_fee": 50},
            ).status_code,
            403,
        )
        self.assertIn(
            self.client.patch(
                f"/api/invoices/{booking_id}/platform-fee",
                headers={"Authorization": f"Bearer {self.other_wrk_token}"},
                json={"platform_fee": 50},
            ).status_code,
            (403, 404),
        )

        # Before worker enters platform fee, customer cannot select Cash or Pay Online or view invoice
        self.assertEqual(
            self.client.post(
                f"/api/payments/{booking_id}/cash/select",
                headers={"Authorization": f"Bearer {self.cust_token}"},
            ).status_code,
            409,
        )

        # Assigned worker saves whole-rupee integer platform fee -> no final invoice yet, customer payment unlocked
        saved = self.client.patch(
            f"/api/invoices/{booking_id}/platform-fee",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"platform_fee": 100},
        )
        self.assertEqual(saved.status_code, 200)
        body = saved.json()
        base_amt = body["base_amount"]
        self.assertEqual(body["platform_fee_amount"], 100)
        self.assertIsInstance(body["platform_fee_amount"], int)
        self.assertEqual(body["total_amount"], round(base_amt + 100, 2))
        self.assertEqual(body["invoice_status"], "not_generated")
        self.assertIsNone(body["invoice_number"])

        # Assigned worker updating fee replaces 100 -> 150 (not 250)
        updated = self.client.patch(
            f"/api/invoices/{booking_id}/platform-fee",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"platform_fee": 150},
        )
        self.assertEqual(updated.status_code, 200)
        updated_body = updated.json()
        self.assertEqual(updated_body["platform_fee_amount"], 150)
        self.assertEqual(updated_body["total_amount"], round(base_amt + 150, 2))

        # Booking details persist saved fee on refresh/reopen
        reopened = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        ).json()
        self.assertEqual(reopened["platform_fee_amount"], 150)
        self.assertTrue(reopened["platform_fee_confirmed"])

        # Customer selects Cash -> Pending, NO invoice yet
        cash_selected = self.client.post(
            f"/api/payments/{booking_id}/cash/select",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(cash_selected.status_code, 200)
        self.assertEqual(cash_selected.json()["payment_status"], "pending")
        self.assertEqual(cash_selected.json()["invoice_status"], "not_generated")
        self.assertEqual(
            self.client.get(
                f"/api/invoices/{booking_id}",
                headers={"Authorization": f"Bearer {self.cust_token}"},
            ).status_code,
            404,
        )

        # Assigned worker clicks Payment Received -> Paid and final invoice + PDF generated
        received = self.client.post(
            f"/api/payments/{booking_id}/cash/receive",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        )
        self.assertEqual(received.status_code, 200)
        self.assertEqual(received.json()["payment_status"], "paid")
        self.assertEqual(received.json()["payment_method"], "cash")
        self.assertEqual(received.json()["invoice_status"], "generated")

        cust_inv = self.client.get(
            f"/api/invoices/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(cust_inv.status_code, 200)
        self.assertEqual(cust_inv.json()["platform_fee_amount"], 150)
        self.assertEqual(cust_inv.json()["total_amount"], round(base_amt + 150, 2))
        self.assertEqual(cust_inv.json()["payment_status"], "paid")

        pdf = self.client.get(
            f"/api/invoices/{booking_id}/pdf",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.headers["content-type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF-"))

        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(Invoice).where(Invoice.booking_id == booking_id)), 1)
            added_events = db.scalars(select(BookingEvent).where(BookingEvent.booking_id == booking_id, BookingEvent.event_type == "platform_fee_added")).all()
            updated_events = db.scalars(select(BookingEvent).where(BookingEvent.booking_id == booking_id, BookingEvent.event_type == "platform_fee_updated")).all()
            self.assertEqual(len(added_events), 1)
            self.assertEqual(len(updated_events), 1)
            booking_row = db.get(Booking, booking_id)
            self.assertEqual(booking_row.status, "completed")
            self.assertEqual(booking_row.payment_status, "paid")

        # Paid booking cannot be modified by worker or admin
        after_paid = self.client.patch(
            f"/api/invoices/{booking_id}/platform-fee",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"platform_fee": 200},
        )
        self.assertEqual(after_paid.status_code, 409)

    def test_arrival_and_completion_otp_separate_workflows_and_arrived_gate(self):
        # 1. Customer creates booking -> Arrival OTP visible to customer; Completion OTP NOT exposed in customer API
        created = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={
                "service_id": self.plumbing["id"],
                "booking_type": "instant",
                "address": "RS Puram, Coimbatore",
            },
        )
        self.assertEqual(created.status_code, 201)
        created_json = created.json()
        booking_id = created_json["id"]
        arrival_otp = created_json["booking_otp"]
        self.assertRegex(arrival_otp, r"^\d{4}$")
        self.assertIsNone(created_json["completion_otp"])
        self.assertFalse(created_json["booking_otp_verified"])

        cust_get = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(cust_get.status_code, 200)
        self.assertIsNone(cust_get.json()["completion_otp"])

        with Session(self.engine) as db:
            db_booking = db.get(Booking, booking_id)
            completion_otp = db_booking.completion_otp
        self.assertRegex(completion_otp, r"^\d{4}$")
        self.assertNotEqual(arrival_otp, completion_otp)

        # Pending booking: worker not assigned -> 403
        pending_verify = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": arrival_otp, "kind": "booking"},
        )
        self.assertEqual(pending_verify.status_code, 403)

        # Worker accepts booking -> worker API still hides both OTPs; cannot verify Arrival OTP when accepted
        accepted = self.client.post(
            f"/api/bookings/{booking_id}/accept",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertIsNone(accepted.json()["booking_otp"])
        self.assertIsNone(accepted.json()["completion_otp"])
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": arrival_otp, "kind": "booking"},
            ).status_code,
            409,
        )

        # Worker on the way -> cannot verify Arrival OTP yet
        self.assertEqual(
            self.client.patch(
                f"/api/bookings/{booking_id}/status",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"status": "on_the_way"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": arrival_otp, "kind": "booking"},
            ).status_code,
            409,
        )

        # Worker marks Arrived
        self.assertEqual(
            self.client.patch(
                f"/api/bookings/{booking_id}/status",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"status": "arrived"},
            ).status_code,
            200,
        )

        # Unsupported kind 'arrival' is rejected (must be 'booking' or 'completion')
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": arrival_otp, "kind": "arrival"},
            ).status_code,
            422,
        )

        # Cannot bypass Arrival OTP to jump to in_progress
        self.assertEqual(
            self.client.patch(
                f"/api/bookings/{booking_id}/status",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"status": "in_progress"},
            ).status_code,
            409,
        )

        # Cannot verify Completion OTP during arrival
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": completion_otp, "kind": "completion"},
            ).status_code,
            409,
        )

        # Unassigned worker rejected with 403
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.other_wrk_token}"},
                json={"otp": arrival_otp, "kind": "booking"},
            ).status_code,
            403,
        )

        # Incorrect Arrival OTP rejected and status stays arrived
        wrong_arrival = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": "9999" if arrival_otp != "9999" else "0000", "kind": "booking"},
        )
        self.assertEqual(wrong_arrival.status_code, 400)
        self.assertEqual(
            self.client.get(
                f"/api/bookings/{booking_id}",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
            ).json()["status"],
            "arrived",
        )

        # Correct Arrival OTP (kind='booking') verifies and permanently transitions booking status to in_progress
        good_arrival = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": arrival_otp, "kind": "booking"},
        )
        self.assertEqual(good_arrival.status_code, 200)
        self.assertTrue(good_arrival.json()["verified"])
        self.assertEqual(good_arrival.json()["booking_id"], booking_id)
        self.assertEqual(good_arrival.json()["otp_kind"], "booking")
        self.assertTrue(good_arrival.json()["booking_otp_verified"])
        self.assertEqual(good_arrival.json()["status"], "in_progress")
        self.assertIsNone(good_arrival.json()["booking_otp"])

        # Refresh preserves in_progress and verified status for BOTH customer and worker in DB; reuse is rejected
        refreshed = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        )
        self.assertEqual(refreshed.status_code, 200)
        self.assertEqual(refreshed.json()["status"], "in_progress")
        self.assertTrue(refreshed.json()["booking_otp_verified"])

        cust_after_verify = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(cust_after_verify.status_code, 200)
        self.assertEqual(cust_after_verify.json()["status"], "in_progress")
        self.assertTrue(cust_after_verify.json()["booking_otp_verified"])
        self.assertIsNone(cust_after_verify.json()["booking_otp"])
        self.assertIsNone(cust_after_verify.json()["completion_otp"])
        with Session(self.engine) as db:
            persisted = db.get(Booking, booking_id)
            self.assertEqual(persisted.status, "in_progress")
            self.assertIsNotNone(persisted.booking_otp_verified_at)

        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": arrival_otp, "kind": "booking"},
            ).status_code,
            409,
        )

        # Separate Completion OTP workflow works independently when in_progress
        wrong_comp = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": "9999" if completion_otp != "9999" else "0000", "kind": "completion"},
        )
        self.assertEqual(wrong_comp.status_code, 400)

        good_comp = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": completion_otp, "kind": "completion"},
        )
        self.assertEqual(good_comp.status_code, 200)
        self.assertEqual(good_comp.json()["status"], "completed")
        self.assertTrue(good_comp.json()["completion_otp_verified"])

        # Reused Completion OTP rejected
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": completion_otp, "kind": "completion"},
            ).status_code,
            409,
        )

    def test_arrival_otp_rate_limits_after_max_failed_attempts(self):
        booking_id = self._create_and_accept_booking()
        for next_status in ("on_the_way", "arrived"):
            self.assertEqual(
                self.client.patch(
                    f"/api/bookings/{booking_id}/status",
                    headers={"Authorization": f"Bearer {self.wrk_token}"},
                    json={"status": next_status},
                ).status_code,
                200,
            )
        cust_booking = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        arrival_otp = cust_booking["booking_otp"]
        wrong_otp = "9999" if arrival_otp != "9999" else "0000"

        for idx in range(settings.otp_max_attempts):
            res = self.client.post(
                f"/api/bookings/{booking_id}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": wrong_otp, "kind": "booking"},
            )
            expected_status = 429 if idx == settings.otp_max_attempts - 1 else 400
            self.assertEqual(res.status_code, expected_status)

        locked = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": arrival_otp, "kind": "booking"},
        )
        self.assertEqual(locked.status_code, 429)

    def test_multiple_bookings_receive_unique_otps_and_cannot_cross_verify(self):
        b1 = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={"service_id": self.plumbing["id"], "booking_type": "instant", "address": "11 Main St, Coimbatore"},
        )
        b2 = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={"service_id": self.plumbing["id"], "booking_type": "instant", "address": "22 Cross St, Coimbatore"},
        )
        self.assertEqual(b1.status_code, 201)
        self.assertEqual(b2.status_code, 201)
        id_a, otp_a = b1.json()["id"], b1.json()["booking_otp"]
        id_b, otp_b = b2.json()["id"], b2.json()["booking_otp"]
        self.assertNotEqual(id_a, id_b)
        self.assertNotEqual(otp_a, otp_b)
        self.assertRegex(otp_a, r"^\d{4}$")
        self.assertRegex(otp_b, r"^\d{4}$")

        # Worker accepts Booking B and moves to arrived; Booking A's OTP MUST NOT verify Booking B
        self.assertEqual(
            self.client.post(f"/api/bookings/{id_b}/accept", headers={"Authorization": f"Bearer {self.wrk_token}"}).status_code,
            200,
        )
        for st in ("on_the_way", "arrived"):
            self.assertEqual(
                self.client.patch(
                    f"/api/bookings/{id_b}/status",
                    headers={"Authorization": f"Bearer {self.wrk_token}"},
                    json={"status": st},
                ).status_code,
                200,
            )

        cross = self.client.post(
            f"/api/bookings/{id_b}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": otp_a, "kind": "booking"},
        )
        self.assertEqual(cross.status_code, 400)

        # Booking B's own OTP verifies Booking B and moves it to in_progress
        own = self.client.post(
            f"/api/bookings/{id_b}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": otp_b, "kind": "booking"},
        )
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.json()["status"], "in_progress")
        self.assertTrue(own.json()["booking_otp_verified"])

        # Booking A remains pending and untouched
        with Session(self.engine) as db:
            row_a = db.get(Booking, id_a)
            row_b = db.get(Booking, id_b)
            self.assertEqual(row_a.status, "pending")
            self.assertIsNone(row_a.booking_otp_verified_at)
            self.assertEqual(row_a.booking_otp, otp_a)
            self.assertEqual(row_b.status, "in_progress")
            self.assertIsNotNone(row_b.booking_otp_verified_at)

    def test_leading_zero_arrival_otp_is_preserved_and_verified(self):
        created = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={"service_id": self.plumbing["id"], "booking_type": "instant", "address": "9 Park Rd, Coimbatore"},
        )
        self.assertEqual(created.status_code, 201)
        booking_id = created.json()["id"]

        with Session(self.engine) as db:
            row = db.get(Booking, booking_id)
            row.booking_otp = "0427"
            db.commit()

        self.assertEqual(
            self.client.post(f"/api/bookings/{booking_id}/accept", headers={"Authorization": f"Bearer {self.wrk_token}"}).status_code,
            200,
        )
        for st in ("on_the_way", "arrived"):
            self.assertEqual(
                self.client.patch(
                    f"/api/bookings/{booking_id}/status",
                    headers={"Authorization": f"Bearer {self.wrk_token}"},
                    json={"status": st},
                ).status_code,
                200,
            )

        cust_view = self.client.get(f"/api/bookings/{booking_id}", headers={"Authorization": f"Bearer {self.cust_token}"}).json()
        self.assertEqual(cust_view["booking_otp"], "0427")

        verified = self.client.post(
            f"/api/bookings/{booking_id}/verify-otp",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"otp": "0427", "kind": "booking"},
        )
        self.assertEqual(verified.status_code, 200)
        self.assertTrue(verified.json()["booking_otp_verified"])
        self.assertEqual(verified.json()["status"], "in_progress")

        cust_after = self.client.get(f"/api/bookings/{booking_id}", headers={"Authorization": f"Bearer {self.cust_token}"}).json()
        self.assertTrue(cust_after["booking_otp_verified"])
        self.assertIsNone(cust_after["booking_otp"])


if __name__ == "__main__":
    unittest.main()
