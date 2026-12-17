import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.session import Base
from app.endpoint.v1.services.router import list_services
from app.models import Service, User, WorkerProfile, WorkerProfileLocation


class ServiceLocationFilterTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        near_worker = User(
            id="worker-near",
            name="Nearby Plumber",
            mobile="+919876543210",
            role="worker",
            is_active=True,
        )
        far_worker = User(
            id="worker-far",
            name="Far Electrician",
            mobile="+919876543211",
            role="worker",
            is_active=True,
        )
        self.db.add_all([
            near_worker,
            far_worker,
            WorkerProfile(
                user_id=near_worker.id,
                category="Plumbing",
                location="Coimbatore",
                verification_status="Approved",
            ),
            WorkerProfile(
                user_id=far_worker.id,
                category="Electrical",
                location="Chennai",
                verification_status="Approved",
            ),
            WorkerProfileLocation(
                user_id=near_worker.id,
                latitude=11.0168,
                longitude=76.9558,
            ),
            WorkerProfileLocation(
                user_id=far_worker.id,
                latitude=13.0827,
                longitude=80.2707,
            ),
            Service(
                id=1,
                name="Pipe repair",
                category="Repairs",
                worker_category="Plumbing",
                base_price=399,
            ),
            Service(
                id=2,
                name="Wiring repair",
                category="Repairs",
                worker_category="Electrical",
                base_price=499,
            ),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_gps_only_filter_returns_services_with_nearby_workers(self):
        services = list_services(
            q=None,
            category=None,
            location=None,
            latitude=11.0168,
            longitude=76.9558,
            db=self.db,
        )

        self.assertEqual([service["id"] for service in services], [1])

