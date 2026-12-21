import unittest
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.session import Base
from app.endpoint.v1.bookings.router import create_charge, decide_charge
from app.endpoint.v1.shared import _booking_data
from app.models import Booking, ChargeRequest, Service, User
from app.schemas import ChargeCreate, ChargeDecision, ChargeItemInput


class ChargeRequestTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.customer = User(id="customer-1", name="Test Customer", mobile="+919876543210", role="customer")
        self.worker = User(id="worker-1", name="Test Worker", mobile="+919876543211", role="worker")
        self.other_worker = User(id="worker-2", name="Other Worker", mobile="+919876543212", role="worker")
        self.service = Service(id=1, name="Pipe repair", category="Repairs", worker_category="Plumbing", base_price=399)
        self.booking = Booking(
            id="booking-1",
            code="WC-TEST-1",
            customer_id=self.customer.id,
            worker_id=self.worker.id,
            service_id=self.service.id,
            scheduled_at=datetime.now(timezone.utc),
            address="42 Test Street",
            base_amount=399,
            status="in_progress",
        )
        self.db.add_all([self.customer, self.worker, self.other_worker, self.service, self.booking])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_worker_requests_itemized_additional_charge_and_customer_approves(self):
        created = create_charge(
            self.booking.id,
            ChargeCreate(
                description="Replace damaged pipe section",
                items=[ChargeItemInput(name="Pipe section", quantity=2, unit_price=100)],
                labour_amount=50,
            ),
            self.db,
            self.worker,
        )
        self.assertEqual(created["requested_amount"], 250)
        self.assertEqual(created["status"], "pending")

        decided = decide_charge(
            created["id"],
            ChargeDecision(decision="approved", note="Approved"),
            self.db,
            self.customer,
        )
        booking = _booking_data(self.db, self.booking)
        self.assertEqual(decided["status"], "approved")
        self.assertEqual(booking["amount"], 649)
        self.assertEqual(booking["charges"][0]["decision_note"], "Approved")

    def test_other_worker_cannot_add_charge_to_booking(self):
        with self.assertRaises(HTTPException) as error:
            create_charge(
                self.booking.id,
                ChargeCreate(description="Extra work", labour_amount=100),
                self.db,
                self.other_worker,
            )
        self.assertEqual(error.exception.status_code, 404)
        self.assertEqual(self.db.query(ChargeRequest).count(), 0)

    def test_worker_cannot_request_charge_after_work_is_completed(self):
        self.booking.status = "completed"
        self.db.commit()
        with self.assertRaises(HTTPException) as error:
            create_charge(
                self.booking.id,
                ChargeCreate(description="Extra work", labour_amount=100),
                self.db,
                self.worker,
            )
        self.assertEqual(error.exception.status_code, 409)
