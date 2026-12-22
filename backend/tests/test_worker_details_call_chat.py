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
from app.models import Booking, Review, User, WorkerProfile


class WorkerDetailsCallChatTests(unittest.TestCase):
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

            other_customer = User(
                id="cust-other",
                name="Other Customer",
                email="other.cust@workerconnect.local",
                mobile="+919800000701",
                role="customer",
                is_verified=True,
                is_active=True,
            )
            other_worker = User(
                id="wrk-other-chat",
                name="Suresh Plumber",
                email="suresh.worker@workerconnect.local",
                mobile="+919800000702",
                role="worker",
                is_verified=True,
                is_active=True,
            )
            db.add_all([other_customer, other_worker])
            db.flush()
            db.add(
                WorkerProfile(
                    user_id=other_worker.id,
                    category="Plumbing",
                    location="Coimbatore",
                    verification_status="Approved",
                    is_available=True,
                )
            )
            db.commit()
            cust = db.scalar(select(User).where(User.email == settings.test_customer_email))
            self.worker_id = worker.id
            self.worker_mobile = worker.mobile
            self.other_worker_id = other_worker.id
            self.cust_token = create_access_token(cust.id, "customer")
            self.wrk_token = create_access_token(worker.id, "worker")
            self.other_cust_token = create_access_token(other_customer.id, "customer")
            self.other_wrk_token = create_access_token(other_worker.id, "worker")

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

        services = self.client.get("/api/services").json()
        self.plumbing = next(s for s in services if s.get("worker_category") == "Plumbing")

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def test_worker_details_call_chat_privacy_reassignment_and_completion(self):
        # 1. Before worker accepts -> customer sees no personal worker details and cannot chat
        created = self.client.post(
            "/api/bookings",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={
                "service_id": self.plumbing["id"],
                "booking_type": "instant",
                "address": "42 RS Puram, Coimbatore",
                "latitude": 11.0168,
                "longitude": 76.9558,
            },
        )
        self.assertEqual(created.status_code, 201)
        booking_id = created.json()["id"]
        self.assertIsNone(created.json()["worker"])
        self.assertIsNone(created.json()["worker_details"])

        early_msg = self.client.post(
            f"/api/bookings/{booking_id}/messages",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={"message": "Hello?"},
        )
        self.assertEqual(early_msg.status_code, 409)

        # Add a real review for the worker to verify average rating & count
        with Session(self.engine) as db:
            b_prior = Booking(
                id="prior-review-b",
                code="WC-PRIOR-1",
                customer_id=created.json()["customer_id"],
                worker_id=self.worker_id,
                service_id=self.plumbing["id"],
                scheduled_at=datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc),
                address="Coimbatore",
                base_amount=299,
                status="completed",
            )
            db.add(b_prior)
            db.flush()
            db.add(
                Review(
                    booking_id=b_prior.id,
                    customer_id=created.json()["customer_id"],
                    worker_id=self.worker_id,
                    rating=5,
                    comment="Fast service",
                )
            )
            db.commit()

        # 2. Worker accepts -> customer immediately gets real worker profile, verified badge, rating, & phone
        accepted = self.client.post(
            f"/api/bookings/{booking_id}/accept",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        )
        self.assertEqual(accepted.status_code, 200)

        cust_view = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        wd = cust_view["worker_details"]
        self.assertIsNotNone(wd)
        self.assertEqual(wd["name"], settings.test_worker_name)
        self.assertTrue(wd["verified"])
        self.assertEqual(wd["phone"], self.worker_mobile)
        self.assertEqual(wd["rating"], 5.0)
        self.assertEqual(wd["review_count"], 1)
        self.assertNotIn("password", str(wd).lower())

        # Worker sees customer basic details
        wrk_view = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        ).json()
        self.assertEqual(wrk_view["customer_details"]["name"], settings.test_customer_name)
        self.assertEqual(wrk_view["customer_details"]["address"], "42 RS Puram, Coimbatore")

        # 3. Customer sends message -> worker receives unread count & message, reads, & replies
        sent_c = self.client.post(
            f"/api/bookings/{booking_id}/messages",
            headers={"Authorization": f"Bearer {self.cust_token}"},
            json={"message": "Please ring the doorbell"},
        )
        self.assertEqual(sent_c.status_code, 201)

        wrk_after_msg = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        ).json()
        self.assertEqual(wrk_after_msg["unread_message_count"], 1)

        wrk_msgs = self.client.get(
            f"/api/bookings/{booking_id}/messages",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
        ).json()
        self.assertEqual(len(wrk_msgs), 1)
        self.assertTrue(wrk_msgs[0]["is_unread"])
        self.assertEqual(wrk_msgs[0]["message"], "Please ring the doorbell")

        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/messages/read",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                f"/api/bookings/{booking_id}",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
            ).json()["unread_message_count"],
            0,
        )

        sent_w = self.client.post(
            f"/api/bookings/{booking_id}/messages",
            headers={"Authorization": f"Bearer {self.wrk_token}"},
            json={"message": "Arriving in 10 minutes"},
        )
        self.assertEqual(sent_w.status_code, 201)

        cust_msgs = self.client.get(
            f"/api/bookings/{booking_id}/messages",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        self.assertEqual([m["message"] for m in cust_msgs], ["Please ring the doorbell", "Arriving in 10 minutes"])

        # 4. Unrelated customer & unassigned worker cannot read or send messages
        for outsider in (self.other_cust_token, self.other_wrk_token):
            self.assertIn(
                self.client.get(
                    f"/api/bookings/{booking_id}/messages",
                    headers={"Authorization": f"Bearer {outsider}"},
                ).status_code,
                (403, 404),
            )
            self.assertIn(
                self.client.post(
                    f"/api/bookings/{booking_id}/messages",
                    headers={"Authorization": f"Bearer {outsider}"},
                    json={"message": "Snooping"},
                ).status_code,
                (403, 404),
            )

        # 5. Reassignment revokes old worker access and shows new worker to customer
        with Session(self.engine) as db:
            b_row = db.get(Booking, booking_id)
            b_row.worker_id = self.other_worker_id
            db.commit()

        self.assertIn(
            self.client.get(
                f"/api/bookings/{booking_id}/messages",
                headers={"Authorization": f"Bearer {self.wrk_token}"},
            ).status_code,
            (403, 404),
        )
        reassigned_view = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        self.assertEqual(reassigned_view["worker_details"]["name"], "Suresh Plumber")
        self.assertEqual(reassigned_view["worker_details"]["phone"], "+919800000702")

        # 6. Complete booking -> phone hidden, chat history retained; Cancel disables new messages
        with Session(self.engine) as db:
            b_row = db.get(Booking, booking_id)
            b_row.status = "completed"
            db.commit()
        completed_view = self.client.get(
            f"/api/bookings/{booking_id}",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        ).json()
        self.assertIsNone(completed_view["worker_details"]["phone"])
        self.assertEqual(
            len(
                self.client.get(
                    f"/api/bookings/{booking_id}/messages",
                    headers={"Authorization": f"Bearer {self.cust_token}"},
                ).json()
            ),
            2,
        )

        with Session(self.engine) as db:
            b_row = db.get(Booking, booking_id)
            b_row.status = "cancelled"
            db.commit()
        self.assertEqual(
            self.client.post(
                f"/api/bookings/{booking_id}/messages",
                headers={"Authorization": f"Bearer {self.cust_token}"},
                json={"message": "After cancel"},
            ).status_code,
            409,
        )

    def test_public_professional_profile_stats_verification_and_privacy(self):
        with Session(self.engine) as db:
            from app.models import Service, WorkerDocument
            cust = db.scalar(select(User).where(User.email == settings.test_customer_email))
            service = db.scalars(select(Service)).first()
            completed_booking = Booking(
                id="bk-profile-done-1",
                code="WC-PROF-1",
                customer_id=cust.id,
                worker_id=self.worker_id,
                service_id=service.id,
                scheduled_at=datetime.now(timezone.utc),
                address="Private Home Address 99",
                base_amount=499,
                status="completed",
            )
            db.add(completed_booking)
            db.add(
                WorkerDocument(
                    id="doc-private-1",
                    worker_id=self.worker_id,
                    filename="secret_aadhaar.pdf",
                    storage_path="secret_aadhaar.pdf",
                    content_type="application/pdf",
                    doc_kind="identity",
                )
            )
            db.add(
                Review(
                    id="rev-profile-1",
                    booking_id=completed_booking.id,
                    customer_id=cust.id,
                    worker_id=self.worker_id,
                    rating=5,
                    comment="Excellent verified repair",
                )
            )
            db.commit()

        verified_res = self.client.get(
            f"/api/workers/{self.worker_id}/profile",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(verified_res.status_code, 200)
        body = verified_res.json()
        self.assertTrue(body["verified"])
        self.assertTrue(body["background_verified"])
        self.assertTrue(body["id_verified"])
        self.assertTrue(body["admin_approved"])
        self.assertGreaterEqual(body["completed_jobs_count"], 1)
        self.assertEqual(body["rating"], 5.0)
        self.assertEqual(body["review_count"], 1)
        self.assertEqual(body["reviews"][0]["comment"], "Excellent verified repair")
        # Strictly exclude private fields/documents/phone/email
        serialized = str(body)
        self.assertNotIn("secret_aadhaar", serialized)
        self.assertNotIn(settings.test_worker_mobile, serialized)
        self.assertNotIn("email", body)
        self.assertNotIn("mobile", body)
        self.assertNotIn("id_document_number", body)

        # Pending unverified worker must NOT receive verified flags and zero reviews returns rating=None
        with Session(self.engine) as db:
            other_wp = db.get(WorkerProfile, self.other_worker_id)
            other_wp.verification_status = "Pending"
            db.commit()

        unverified_res = self.client.get(
            f"/api/workers/{self.other_worker_id}/profile",
            headers={"Authorization": f"Bearer {self.cust_token}"},
        )
        self.assertEqual(unverified_res.status_code, 200)
        u_body = unverified_res.json()
        self.assertFalse(u_body["verified"])
        self.assertFalse(u_body["background_verified"])
        self.assertFalse(u_body["id_verified"])
        self.assertFalse(u_body["admin_approved"])
        self.assertIsNone(u_body["rating"])
        self.assertEqual(u_body["review_count"], 0)
        self.assertEqual(u_body["completed_jobs_count"], 0)


if __name__ == "__main__":
    unittest.main()
