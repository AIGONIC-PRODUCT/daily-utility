import unittest
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.session import Base
from app.endpoint.v1.profile.router import get_booking_review, review_booking
from app.models import Booking, Review, Service, User
from app.schemas import ReviewCreate


class BookingReviewTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.customer = User(id="customer-1", name="Test Customer", mobile="+919876543210", role="customer")
        self.worker = User(id="worker-1", name="Test Worker", mobile="+919876543211", role="worker")
        self.other_customer = User(id="customer-2", name="Other Customer", mobile="+919876543212", role="customer")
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
            status="completed",
        )
        self.db.add_all([self.customer, self.worker, self.other_customer, self.service, self.booking])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_customer_can_submit_and_retrieve_one_review(self):
        self.assertIsNone(get_booking_review(self.booking.id, self.db, self.customer))
        created = review_booking(self.booking.id, ReviewCreate(rating=5, comment="Excellent work"), self.db, self.customer)
        fetched = get_booking_review(self.booking.id, self.db, self.customer)
        self.assertEqual(created["rating"], 5)
        self.assertEqual(fetched["comment"], "Excellent work")
        with self.assertRaises(HTTPException) as duplicate:
            review_booking(self.booking.id, ReviewCreate(rating=4, comment="Updated"), self.db, self.customer)
        self.assertEqual(duplicate.exception.status_code, 409)
        self.assertEqual(self.db.query(Review).count(), 1)

    def test_other_customer_cannot_read_or_submit_review(self):
        with self.assertRaises(HTTPException) as read_error:
            get_booking_review(self.booking.id, self.db, self.other_customer)
        with self.assertRaises(HTTPException) as submit_error:
            review_booking(self.booking.id, ReviewCreate(rating=5), self.db, self.other_customer)
        self.assertEqual(read_error.exception.status_code, 404)
        self.assertEqual(submit_error.exception.status_code, 404)

    def test_review_is_rejected_before_booking_completion(self):
        self.booking.status = "in_progress"
        self.db.commit()
        with self.assertRaises(HTTPException) as error:
            review_booking(self.booking.id, ReviewCreate(rating=5), self.db, self.customer)
        self.assertEqual(error.exception.status_code, 409)
