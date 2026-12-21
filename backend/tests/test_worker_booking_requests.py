import unittest
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.dependencies import get_db
from app.core.security import create_access_token
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.models import Booking, User, WorkerProfile


class WorkerBookingRequestVisibilityTests(unittest.TestCase):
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
            customer.mobile = "+919876500111"

            other_customer = User(
                id="cust-unauth",
                name="Other Customer",
                email="other.cust.req@workerconnect.local",
                mobile="+919800000801",
                role="customer",
                is_verified=True,
                is_active=True,
            )
            other_cat_worker = User(
                id="wrk-elec-unauth",
                name="Ramesh Electrician",
                email="ramesh.elec@workerconnect.local",
                mobile="+919800000802",
                role="worker",
                is_verified=True,
                is_active=True,
            )
            peer_plumber = User(
                id="wrk-plumber-2",
                name="Suresh Plumber",
                email="suresh.req@workerconnect.local",
                mobile="+919800000803",
                role="worker",
                is_verified=True,
                is_active=True,
            )
            db.add_all([other_customer, other_cat_worker, peer_plumber])
            db.flush()
            db.add_all([
                WorkerProfile(
                    user_id=other_cat_worker.id,
                    category="Electrical",
                    location="Coimbatore",
                    verification_status="Approved",
                    is_available=True,
                ),
                WorkerProfile(
                    user_id=peer_plumber.id,
                    category="Plumbing",
                    location="Coimbatore",
                    verification_status="Approved",
                    is_available=True,
                ),
            ])
            db.commit()
            self.customer_mobile = customer.mobile
            self.customer_name = customer.name
            self.cust_token = create_access_token(customer.id, "customer")
            self.wrk_token = create_access_token(worker.id, "worker")
            self.other_cust_token = create_access_token(other_customer.id, "customer")
            self.other_cat_wrk_token = create_access_token(other_cat_worker.id, "worker")
            self.peer_plumber_token = create_access_token(peer_plumber.id, "worker")
            self.worker_id = worker.id

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

        services = self.client.get("/api/services").json()
        self.plumbing = next(s for s in services if s.get("worker_category") == "Plumbing")

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def test_instant_and_scheduled_requests_expose_customer_phone_and_exact_schedule_only_to_authorized_workers(self):
        # 1. Instant booking -> pending request exposes customer phone, booking_type=instant, scheduled_at=None
        instant_resp = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={
                "service_id": self.plumbing["id"],
                "booking_type": "instant",
                "address": "12 Race Course Rd, Coimbatore",
            },
        )
        self.assertEqual(instant_resp.status_code, 201)
        instant_id = instant_resp.json()["id"]

        # 2. Scheduled booking -> preserves exact customer-selected schedule
        target_schedule = "2027-06-22T05:00:00Z"
        sched_resp = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={
                "service_id": self.plumbing["id"],
                "booking_type": "scheduled",
                "scheduled_at": target_schedule,
                "address": "99 Avinashi Rd, Coimbatore",
            },
        )
        self.assertEqual(sched_resp.status_code, 201)
        sched_id = sched_resp.json()["id"]

        # Worker dashboard before accepting
        dash = self.client.get(
            "/api/worker/dashboard",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        )
        self.assertEqual(dash.status_code, 200)
        jobs = {job["id"]: job for job in dash.json()["jobs"]}
        self.assertIn(instant_id, jobs)
        self.assertIn(sched_id, jobs)

        instant_job = jobs[instant_id]
        self.assertEqual(instant_job["booking_type"], "instant")
        self.assertIsNone(instant_job["scheduled_at"])
        self.assertEqual(instant_job["customer_details"]["name"], self.customer_name)
        self.assertEqual(instant_job["customer_details"]["phone"], self.customer_mobile)
        self.assertNotIn("email", instant_job["customer_details"])
        self.assertNotIn("password", str(instant_job["customer_details"]).lower())

        sched_job = jobs[sched_id]
        self.assertEqual(sched_job["booking_type"], "scheduled")
        self.assertIsNotNone(sched_job["scheduled_at"])
        parsed_sched = datetime.fromisoformat(sched_job["scheduled_at"].replace("Z", "+00:00"))
        self.assertEqual(parsed_sched, datetime(2027, 6, 22, 5, 0, tzinfo=timezone.utc))
        self.assertEqual(sched_job["customer_details"]["name"], self.customer_name)
        self.assertEqual(sched_job["customer_details"]["phone"], self.customer_mobile)

        # Unauthorized worker (different category, not offered) & unrelated customer cannot access
        self.assertEqual(
            self.client.get(
                f"/api/bookings/{instant_id}",
                headers={"Authorization": f"Bearer {self.other_cat_wrk_token}"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/bookings/{sched_id}",
                headers={"Authorization": f"Bearer {self.other_cust_token}"},
            ).status_code,
            404,
        )
        other_dash_ids = {
            j["id"]
            for j in self.client.get(
                "/api/worker/dashboard",
                headers={"Authorization": f"Bearer {self.other_cat_wrk_token}"},
            ).json()["jobs"]
        }
        self.assertNotIn(instant_id, other_dash_ids)
        self.assertNotIn(sched_id, other_dash_ids)

        # Peer plumber accepts instant booking -> peer sees phone; declined/other worker loses access
        accepted = self.client.post(
            f"/api/bookings/{instant_id}/accept",
            headers={"Authorization": f"Bearer {self.peer_plumber_token}"},
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json()["customer_details"]["phone"], self.customer_mobile)
        self.assertEqual(
            self.client.get(
                f"/api/bookings/{instant_id}",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
            ).status_code,
            404,
        )

        # Completed booking hides customer phone from worker again
        with Session(self.engine) as db:
            row = db.get(Booking, instant_id)
            row.status = "completed"
            db.commit()
        completed = self.client.get(
            f"/api/bookings/{instant_id}",
            headers={"Authorization": f"Bearer {self.peer_plumber_token}"},
        )
        self.assertEqual(completed.status_code, 200)
        self.assertIsNone(completed.json()["customer_details"]["phone"])
