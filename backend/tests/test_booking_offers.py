import unittest
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.session import Base
from app.endpoint.v1.bookings.router import accept_booking, cancel_accepted_booking, create_booking
from app.endpoint.v1.agency.router import agency_workers
from app.endpoint.v1.profile.router import update_worker_availability
from app.endpoint.v1.workers.router import worker_dashboard
from app.models import BookingOffer, Notification, Service, User, WorkerProfile
from app.schemas import BookingCreate, WorkerAvailabilityUpdate


class BookingOfferTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.customer = User(
            id="customer-1",
            name="Test Customer",
            mobile="+919876543210",
            role="customer",
            is_active=True,
        )
        self.available_worker = User(
            id="worker-available",
            name="Available Worker",
            mobile="+919876543211",
            role="worker",
            is_active=True,
        )
        self.offline_worker = User(
            id="worker-offline",
            name="Offline Worker",
            mobile="+919876543212",
            role="worker",
            is_active=True,
        )
        self.replacement_worker = User(
            id="worker-replacement",
            name="Replacement Worker",
            mobile="+919876543213",
            role="worker",
            is_active=True,
        )
        self.other_category_worker = User(
            id="worker-electrical",
            name="Electrical Worker",
            mobile="+919876543215",
            role="worker",
            is_active=True,
        )
        self.agency = User(
            id="agency-1",
            name="Test Agency",
            mobile="+919876543214",
            role="agency",
            is_active=True,
        )
        self.db.add_all([
            self.customer,
            self.agency,
            self.available_worker,
            self.offline_worker,
            self.replacement_worker,
            self.other_category_worker,
            WorkerProfile(
                user_id=self.available_worker.id,
                category="Plumbing",
                location="Coimbatore",
                verification_status="Approved",
                is_available=True,
            ),
            WorkerProfile(
                user_id=self.offline_worker.id,
                category="Plumbing",
                location="Coimbatore",
                verification_status="Approved",
                is_available=False,
            ),
            WorkerProfile(
                user_id=self.replacement_worker.id,
                category="Plumbing",
                location="Coimbatore",
                verification_status="Approved",
                is_available=True,
            ),
            WorkerProfile(
                user_id=self.other_category_worker.id,
                category="Electrical",
                location="Coimbatore",
                verification_status="Approved",
                is_available=True,
            ),
            Service(
                id=1,
                name="Pipe repair",
                category="Repairs",
                worker_category="Plumbing",
                base_price=399,
            ),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_instant_offers_withdraw_on_accept_and_cancel_reoffers(self):
        booking = create_booking(
            BookingCreate(
                service_id=1,
                booking_type="instant",
                address="42 Test Street, Coimbatore",
                latitude=11.0168,
                longitude=76.9558,
            ),
            BackgroundTasks(),
            self.db,
            self.customer,
        )

        offers = self.db.scalars(
            select(BookingOffer).where(BookingOffer.booking_id == booking["id"])
        ).all()
        self.assertEqual({offer.worker_id for offer in offers}, {
            self.available_worker.id,
            self.replacement_worker.id,
        })
        self.assertIsNone(self.db.scalar(
            select(Notification.id).where(
                Notification.booking_id == booking["id"],
                Notification.user_id == self.other_category_worker.id,
                Notification.kind == "job_request",
            )
        ))

        accept_booking(booking["id"], BackgroundTasks(), self.db, self.available_worker)
        self.db.expire_all()
        withdrawn_offer = self.db.scalar(
            select(BookingOffer).where(
                BookingOffer.booking_id == booking["id"],
                BookingOffer.worker_id == self.replacement_worker.id,
            )
        )
        self.assertEqual(withdrawn_offer.status, "withdrawn")
        self.assertIsNone(self.db.scalar(
            select(Notification.id).where(
                Notification.booking_id == booking["id"],
                Notification.user_id == self.replacement_worker.id,
                Notification.kind == "job_request",
            )
        ))
        self.assertIsNone(self.db.scalar(
            select(BookingOffer.id).where(
                BookingOffer.booking_id == booking["id"],
                BookingOffer.worker_id == self.offline_worker.id,
            )
        ))
        self.assertIsNotNone(self.db.scalar(
            select(Notification.id).where(
                Notification.booking_id == booking["id"],
                Notification.user_id == self.customer.id,
                Notification.title == "Booking Request Received",
            )
        ))
        self.assertIsNotNone(self.db.scalar(
            select(Notification.id).where(
                Notification.booking_id == booking["id"],
                Notification.user_id == self.customer.id,
                Notification.title == "Booking Accepted",
            )
        ))

        cancelled = cancel_accepted_booking(booking["id"], BackgroundTasks(), self.db, self.available_worker)
        self.assertEqual(cancelled["status"], "pending")
        self.assertIsNone(cancelled["worker_id"])
        self.assertIsNone(self.db.scalar(
            select(Notification.id).where(
                Notification.booking_id == booking["id"],
                Notification.user_id == self.customer.id,
                Notification.title == "Professional cancelled the booking",
            )
        ))
        self.db.refresh(withdrawn_offer)
        self.assertEqual(withdrawn_offer.status, "pending")

    def test_scheduled_request_only_offers_to_available_workers(self):
        booking = create_booking(
            BookingCreate(
                service_id=1,
                booking_type="scheduled",
                scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
                address="42 Test Street, Coimbatore",
            ),
            BackgroundTasks(),
            self.db,
            self.customer,
        )

        offers = self.db.scalars(
            select(BookingOffer).where(BookingOffer.booking_id == booking["id"])
        ).all()
        self.assertEqual(
            {offer.worker_id for offer in offers},
            {self.available_worker.id, self.replacement_worker.id},
        )

    def test_agency_worker_list_includes_account_active_status(self):
        workers = agency_workers(self.db, self.agency)

        by_id = {worker["id"]: worker for worker in workers}
        self.assertTrue(by_id[self.available_worker.id]["is_active"])
        self.assertTrue(by_id[self.available_worker.id]["worker_profile"]["is_available"])

    def test_pending_worker_cannot_turn_availability_on(self):
        pending_worker = User(
            id="worker-pending",
            name="Pending Worker",
            mobile="+919876543219",
            role="worker",
            is_active=True,
        )
        self.db.add_all([
            pending_worker,
            WorkerProfile(
                user_id=pending_worker.id,
                category="Plumbing",
                location="Coimbatore",
                verification_status="Pending",
                is_available=False,
            ),
        ])
        self.db.commit()

        with self.assertRaises(HTTPException) as ctx:
            update_worker_availability(WorkerAvailabilityUpdate(is_available=True), self.db, pending_worker)
        self.assertEqual(ctx.exception.status_code, 403)

        booking = create_booking(
            BookingCreate(
                service_id=1,
                booking_type="instant",
                address="100 Race Course Rd, Coimbatore",
            ),
            BackgroundTasks(),
            self.db,
            self.customer,
        )
        offer_ids = {
            offer.worker_id
            for offer in self.db.scalars(select(BookingOffer).where(BookingOffer.booking_id == booking["id"])).all()
        }
        self.assertNotIn(pending_worker.id, offer_ids)
        dash = worker_dashboard(self.db, pending_worker)
        self.assertFalse(dash["is_available"])
        self.assertEqual(dash["verification_status"], "Pending")
        self.assertEqual(dash["jobs"], [])

        saved_off = update_worker_availability(WorkerAvailabilityUpdate(is_available=False), self.db, pending_worker)
        self.assertFalse(saved_off["is_available"])

