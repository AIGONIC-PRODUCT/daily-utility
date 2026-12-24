import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_db
from app.core.security import create_access_token
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.models import Booking, Service, ServiceCategory, ServiceSubcategory, User


class HelpChatbotTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        _seed(self.db)

        plumbing_cat = self.db.scalar(select(ServiceCategory).where(ServiceCategory.name == "Plumbing"))
        if not plumbing_cat:
            plumbing_cat = ServiceCategory(name="Plumbing", slug="plumbing", description="Pipes and leaks", active=True)
            self.db.add(plumbing_cat)
            self.db.flush()
        for sub_name, sub_slug in [("Drainage", "drainage"), ("Pipe Leakage", "pipe-leakage"), ("Tap & Faucet", "tap-faucet")]:
            exists = self.db.scalar(
                select(ServiceSubcategory).where(
                    ServiceSubcategory.category_id == plumbing_cat.id,
                    ServiceSubcategory.slug == sub_slug,
                )
            )
            if not exists:
                self.db.add(ServiceSubcategory(category_id=plumbing_cat.id, name=sub_name, slug=sub_slug, active=True))

        self.ac_service = self.db.scalar(select(Service).where(Service.category == "AC & Appliances"))
        if not self.ac_service:
            self.ac_service = Service(
                name="AC Service & Gas Check",
                category="AC & Appliances",
                subcategory="AC Service & Repair",
                worker_category="AC technician",
                description="Full split AC inspection",
                base_price=799,
                duration="1 hour",
                active=True,
            )
            self.db.add(self.ac_service)
        self.customer_a = User(name="Customer Alpha", email="alpha@test.local", mobile="+919111111101", role="customer")
        self.customer_b = User(name="Customer Beta", email="beta@test.local", mobile="+919111111102", role="customer")
        self.db.add_all([self.customer_a, self.customer_b])
        self.db.flush()

        plumbing_svc = self.db.scalar(select(Service).where(Service.category == "Plumbing"))
        self.booking_a = Booking(
            code="WC-ALPHA-1",
            customer_id=self.customer_a.id,
            service_id=plumbing_svc.id,
            scheduled_at=datetime.now(timezone.utc),
            booking_type="instant",
            address="12 Alpha Street",
            status="accepted",
            base_amount=float(plumbing_svc.base_price),
        )
        self.booking_b = Booking(
            code="WC-BETA-99",
            customer_id=self.customer_b.id,
            service_id=plumbing_svc.id,
            scheduled_at=datetime.now(timezone.utc),
            booking_type="instant",
            address="99 Secret Road",
            status="in_progress",
            base_amount=float(plumbing_svc.base_price),
        )
        self.db.add_all([self.booking_a, self.booking_b])
        self.db.commit()

        def override_db():
            yield self.db

        app.dependency_overrides[get_db] = override_db

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)
        self.db.close()
        self.engine.dispose()

    def test_chatbot_uses_live_database_categories_subcategories_prices_and_booking_privacy(self):
        token_a = create_access_token(self.customer_a.id, "customer")
        with patch("app.endpoint.v1.ai.router.settings.ai_base_url", ""), \
             patch("app.endpoint.v1.ai.router.settings.ai_model", ""), \
             patch("app.endpoint.v1.ai.router.settings.bow_url", ""), \
             patch("app.ai.settings.ai_base_url", ""), \
             patch("app.ai.settings.ai_model", ""):
            with TestClient(app) as client:
                # 1. AI Photo Detection endpoint is removed
                removed = client.post("/api/ai/detect-service")
                self.assertIn(removed.status_code, {404, 405})

                # 2. Available services returns live categories
                cats = client.post("/api/ai/chat", json={"message": "What services are available?", "history": [], "language": "en"})
                self.assertEqual(cats.status_code, 200)
                self.assertIn("Plumbing", cats.json()["reply"])
                self.assertIn("AC & Appliances", cats.json()["reply"])

                # 3. Plumbing question returns live subcategories
                plumb = client.post("/api/ai/chat", json={"message": "What plumbing services are available?", "history": [], "language": "en"})
                self.assertEqual(plumb.status_code, 200)
                self.assertIn("Drainage", plumb.json()["reply"])
                self.assertIn("Pipe Leakage", plumb.json()["reply"])
                self.assertIn("Tap & Faucet", plumb.json()["reply"])

                # 4. Price query reflects real DB price and Admin updates dynamically
                original_price = int(float(self.ac_service.base_price))
                price1 = client.post("/api/ai/chat", json={"message": "What is the price for AC service?", "history": [], "language": "en"})
                self.assertIn(f"₹{original_price:,}", price1.json()["reply"])
                self.ac_service.discount_percent = 0
                self.ac_service.base_price = 949
                self.db.commit()
                price2 = client.post("/api/ai/chat", json={"message": "What is the price for AC service?", "history": [], "language": "en"})
                self.assertIn("₹949", price2.json()["reply"])

                # 5. Authenticated customer sees own booking status and cannot access another customer's booking
                own_status = client.post(
                    "/api/ai/chat",
                    headers={"Authorization": f"Bearer {token_a}"},
                    json={"message": "What is my booking status?", "history": [], "language": "en"},
                )
                self.assertIn("WC-ALPHA-1", own_status.json()["reply"])
                self.assertNotIn("WC-BETA-99", own_status.json()["reply"])

                cross_customer = client.post(
                    "/api/ai/chat",
                    headers={"Authorization": f"Bearer {token_a}"},
                    json={"message": "Status of WC-BETA-99", "history": [], "language": "en"},
                )
                self.assertNotIn("in_progress", cross_customer.json()["reply"])
                self.assertIn("own account", cross_customer.json()["reply"])

                # 6. Guest asking to create a booking gets actionable sign-in / browse guidance instead of unrecognized fallback
                guest_book = client.post(
                    "/api/ai/chat",
                    json={"message": "Create a booking for me", "history": [], "language": "en"},
                )
                self.assertEqual(guest_book.status_code, 200)
                self.assertIn("sign in", guest_book.json()["reply"].lower())
                self.assertTrue(any(a.get("path") == "/login" for a in guest_book.json().get("actions", [])))


if __name__ == "__main__":
    unittest.main()
