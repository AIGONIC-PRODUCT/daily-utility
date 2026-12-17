import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import Base
from app.endpoint.v1.auth.router import admin_login, login_password
from app.models import User
from app.schemas import LoginPasswordRequest


class AdminAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.admin = User(
            id="admin-1",
            name="Test Administrator",
            email="admin@example.test",
            mobile="+919876543210",
            role="agency",
            password_hash=hash_password("AdminTest123!"),
            is_active=True,
        )
        self.customer = User(
            id="customer-1",
            name="Test Customer",
            email="customer@example.test",
            mobile="+919876543211",
            role="customer",
            password_hash=hash_password("CustomerTest123!"),
            is_active=True,
        )
        self.db.add_all([self.admin, self.customer])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_admin_can_sign_in_only_through_admin_endpoint(self):
        credentials = LoginPasswordRequest(email_or_id=self.admin.email, password="AdminTest123!")

        result = admin_login(credentials, self.db)

        self.assertEqual(result["user"]["role"], "agency")
        with self.assertRaises(HTTPException) as error:
            login_password(credentials, self.db)
        self.assertEqual(error.exception.status_code, 401)

    def test_regular_user_cannot_use_admin_endpoint(self):
        credentials = LoginPasswordRequest(email_or_id=self.customer.email, password="CustomerTest123!")

        with self.assertRaises(HTTPException) as error:
            admin_login(credentials, self.db)
        self.assertEqual(error.exception.status_code, 401)

