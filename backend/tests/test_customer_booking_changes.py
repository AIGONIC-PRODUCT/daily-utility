import unittest
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.session import Base
from app.endpoint.v1.bookings.router import cancel_customer_booking, reschedule_booking
from app.models import Booking, BookingEvent, BookingOffer, Notification, Service, User, WorkerProfile
from app.schemas import BookingCancellationRequest, BookingRescheduleRequest


class CustomerBookingChangeTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.customer = User(id="customer-1", name="Test Customer", mobile="+919876543210", role="customer")
        self.other_customer = User(id="customer-2", name="Other Customer", mobile="+919876543211", role="customer")
        self.worker = User(id="worker-1", name="Test Worker", mobile="+919876543212", role="worker")
        self.other_worker = User(id="worker-2", name="Other Worker", mobile="+919876543213", role="worker")
        self.service = Service(id=1, name="Pipe repair", category="Repairs", worker_category="Plumbing", base_price=399)
        self.booking = Booking(
            id="booking-1",
            code="WC-TEST-1",
            customer_id=self.customer.id,
            worker_id=self.worker.id,
            service_id=self.service.id,
            scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
            address="42 Test Street",
            base_amount=399,
            status="assigned",
        )
        self.db.add_all([
            self.customer,
            self.other_customer,
            self.worker,
            self.other_worker,
            self.service,
            self.booking,
            WorkerProfile(user_id=self.worker.id, category="Plumbing", verification_status="Approved", is_available=True),
            WorkerProfile(user_id=self.other_worker.id, category="Electrical", verification_status="Approved", is_available=True),
        ])
        self.db.add(BookingOffer(booking_id=self.booking.id, worker_id=self.worker.id, status="pending"))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_customer_can_cancel_before_travel_with_reason_and_zero_fee(self):
        response = cancel_customer_booking(
            self.booking.id,
            BookingCancellationRequest(reason="Plans changed"),
            BackgroundTasks(),
            self.db,
            self.customer,
        )
        self.assertEqual(response["booking"]["status"], "cancelled")
        self.assertEqual(response["cancellation_fee_amount"], 0)
        event = self.db.scalar(select(BookingEvent).where(BookingEvent.booking_id == self.booking.id))
        self.assertIn("Plans changed", event.note)
        self.assertIsNotNone(self.db.scalar(select(Notification.id).where(
            Notification.booking_id == self.booking.id,
            Notification.user_id == self.worker.id,
        )))

    def test_customer_cancelling_accepted_booking_marks_worker_offer_cancelled(self):
        self.booking.status = "accepted"
        offer = self.db.scalar(select(BookingOffer).where(BookingOffer.booking_id == self.booking.id))
        offer.status = "accepted"
        self.db.commit()

        response = cancel_customer_booking(
            self.booking.id,
            BookingCancellationRequest(reason="Plans changed"),
            BackgroundTasks(),
            self.db,
            self.customer,
        )

        self.assertEqual(response["booking"]["status"], "cancelled")
        self.db.refresh(offer)
        self.assertEqual(offer.status, "cancelled")

    def test_customer_can_reschedule_and_matching_workers_are_reoffered(self):
        new_time = datetime.now(timezone.utc) + timedelta(days=3)
        response = reschedule_booking(
            self.booking.id,
            BookingRescheduleRequest(scheduled_at=new_time, reason="Need a later appointment"),
            BackgroundTasks(),
            self.db,
            self.customer,
        )
        self.db.refresh(self.booking)
        offers = self.db.scalars(select(BookingOffer).where(BookingOffer.booking_id == self.booking.id)).all()
        self.assertEqual(response["reschedule_fee_amount"], 0)
        self.assertEqual(response["booking"]["status"], "pending")
        self.assertIsNone(self.booking.worker_id)
        self.assertEqual(self.booking.booking_type, "scheduled")
        self.assertEqual({offer.worker_id for offer in offers if offer.status == "pending"}, {self.worker.id})
        self.assertEqual(self.db.scalar(select(BookingOffer.status).where(
            BookingOffer.booking_id == self.booking.id,
            BookingOffer.worker_id == self.worker.id,
        )), "pending")
        self.assertIsNone(self.db.scalar(select(BookingOffer.id).where(
            BookingOffer.booking_id == self.booking.id,
            BookingOffer.worker_id == self.other_worker.id,
        )))

    def test_customer_cannot_modify_another_customers_booking(self):
        with self.assertRaises(HTTPException) as error:
            cancel_customer_booking(
                self.booking.id,
                BookingCancellationRequest(reason="Plans changed"),
                BackgroundTasks(),
                self.db,
                self.other_customer,
            )
        self.assertEqual(error.exception.status_code, 404)

    def test_reschedule_rejects_a_past_time(self):
        with self.assertRaises(HTTPException) as error:
            reschedule_booking(
                self.booking.id,
                BookingRescheduleRequest(
                    scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=5),
                    reason="Need a later appointment",
                ),
                BackgroundTasks(),
                self.db,
                self.customer,
            )
        self.assertEqual(error.exception.status_code, 422)
