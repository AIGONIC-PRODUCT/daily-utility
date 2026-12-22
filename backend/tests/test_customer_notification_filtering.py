import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.dependencies import get_db
from app.core.security import create_access_token
from app.db.session import Base
from app.endpoint.v1.shared import _notify, _seed
from app.main import app
from app.models import Booking, Notification, User, WorkerProfile


class CustomerNotificationFilteringTests(unittest.TestCase):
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
            customer = db.scalar(select(User).where(User.email == settings.test_customer_email))
            agency = db.scalar(select(User).where(User.role == "agency"))
            db.commit()
            self.customer_id = customer.id
            self.worker_id = worker.id
            self.worker_name = worker.name
            self.cust_token = create_access_token(customer.id, "customer")
            self.wrk_token = create_access_token(worker.id, "worker")
            self.adm_token = create_access_token(agency.id, "agency")

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        services = self.client.get("/api/services").json()
        self.plumbing = next(s for s in services if s.get("worker_category") == "Plumbing")

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def _cust_notifications(self):
        res = self.client.get(
            "/api/notifications",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(res.status_code, 200)
        return res.json()

    def test_customer_receives_only_three_booking_notifications_across_full_workflow(self):
        # 1. Create booking -> Booking Request Received
        created = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={
                "service_id": self.plumbing["id"],
                "booking_type": "instant",
                "address": "42 Race Course Rd, Coimbatore",
            },
        )
        self.assertEqual(created.status_code, 201)
        booking = created.json()
        bid = booking["id"]
        code = booking["code"]

        notes = self._cust_notifications()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["title"], "Booking Request Received")
        self.assertEqual(
            notes[0]["message"],
            f"We received your service request {code} and are finding an available professional.",
        )

        # 2. Worker accepts -> Booking Accepted
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{bid}/accept",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
            ).status_code,
            200,
        )
        notes = self._cust_notifications()
        self.assertEqual([n["title"] for n in notes], ["Booking Accepted", "Booking Request Received"])
        self.assertEqual(notes[0]["message"], f"{self.worker_name} accepted your booking {code}.")

        # 3 & 4. On The Way + Arrived -> NO new customer notification
        self.assertEqual(
            self.client.patch(
                f"/api/bookings/{bid}/status",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"status": "on_the_way"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/bookings/{bid}/status",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"status": "arrived"},
            ).status_code,
            200,
        )
        self.assertEqual(len(self._cust_notifications()), 2)

        # 5. Arrival OTP verified -> NO new customer notification
        cust_view = self.client.get(
            f"/api/bookings/{bid}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        arrival_otp = cust_view["booking_otp"]
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{bid}/verify-otp",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"otp": arrival_otp, "type": "booking"},
            ).status_code,
            200,
        )
        self.assertEqual(len(self._cust_notifications()), 2)

        # 6. Worker marks service completed -> Service Completed
        self.assertEqual(
            self.client.patch(
                f"/api/bookings/{bid}/status",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"status": "completed"},
            ).status_code,
            200,
        )
        notes = self._cust_notifications()
        self.assertEqual(
            [n["title"] for n in notes],
            ["Service Completed", "Booking Accepted", "Booking Request Received"],
        )
        self.assertEqual(notes[0]["message"], f"Your service for {code} has been completed.")

        # 7, 8, 9, 10. Platform fee saved, Cash selected, Payment Received, Final Invoice generated -> NO new customer notification
        self.assertEqual(
            self.client.patch(
                f"/api/invoices/{bid}/platform-fee",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
                json={"platform_fee": 100},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/payments/{bid}/cash/select",
                headers={"Authorization": f"Bearer {self.cust_token}"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/payments/{bid}/cash/receive",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
            ).status_code,
            200,
        )
        final_notes = self._cust_notifications()
        self.assertEqual(
            [n["title"] for n in final_notes],
            ["Service Completed", "Booking Accepted", "Booking Request Received"],
        )

        # Worker & Admin notifications remain active and unaffected
        wrk_notes = self.client.get(
            "/api/notifications",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        ).json()
        self.assertTrue(any(n["title"] == "Cash payment pending confirmation" for n in wrk_notes))
        adm_notes = self.client.get(
            "/api/notifications",
            headers={"Authorization": f"Bearer {self.adm_token}"},
        ).json()
        self.assertTrue(any(n["title"] == "Cash payment received" for n in adm_notes))

    def test_legacy_intermediate_notifications_hidden_and_duplicates_suppressed(self):
        with Session(self.engine) as db:
            db.add_all([
                Notification(
                    user_id=self.customer_id,
                    title="Professional is on the way",
                    message="Legacy intermediate status",
                    kind="booking",
                    booking_id="b-legacy",
                ),
                Notification(
                    user_id=self.customer_id,
                    title="Payment options ready",
                    message="Legacy payment status",
                    kind="payment",
                    booking_id="b-legacy",
                ),
                Notification(
                    user_id=self.customer_id,
                    title="Complaint resolved",
                    message="Unrelated category preserved",
                    kind="complaint",
                    booking_id="b-legacy",
                ),
            ])
            _notify(
                db,
                self.customer_id,
                "Booking Request Received",
                "We received your service request WC-DUP-1 and are finding an available professional.",
                "booking",
                "b-dup",
            )
            _notify(
                db,
                self.customer_id,
                "Booking Request Received",
                "We received your service request WC-DUP-1 and are finding an available professional.",
                "booking",
                "b-dup",
            )
            db.commit()

        notes = self._cust_notifications()
        titles = [n["title"] for n in notes]
        self.assertNotIn("Professional is on the way", titles)
        self.assertNotIn("Payment options ready", titles)
        self.assertIn("Complaint resolved", titles)
        self.assertEqual(titles.count("Booking Request Received"), 1)
