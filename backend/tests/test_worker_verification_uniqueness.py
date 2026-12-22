import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.dependencies import get_db
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.models import Booking, BookingOffer, Notification, User, WorkerDocument, WorkerProfile

PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
JPG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF"


class WorkerVerificationAndUniquenessTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.prev_upload_dir = settings.upload_dir
        settings.upload_dir = self.tmp_dir.name

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            _seed(db)

        def override_get_db():
            with Session(self.engine) as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()
        settings.upload_dir = self.prev_upload_dir
        self.tmp_dir.cleanup()

    def _verify_register_otp(self, mobile: str) -> str:
        sent: list[str] = []
        with patch("app.endpoint.v1.auth.router._send_otp_sms", side_effect=lambda _m, code: sent.append(code)):
            send_res = self.client.post("/api/auth/otp/send", json={"mobile": mobile, "purpose": "register"})
        self.assertEqual(send_res.status_code, 200, send_res.text)
        verify_res = self.client.post("/api/auth/otp/verify", json={"mobile": mobile, "purpose": "register", "otp": sent[0]})
        self.assertEqual(verify_res.status_code, 200, verify_res.text)
        return sent[0]

    def _admin_headers(self) -> dict[str, str]:
        admin_res = self.client.post("/api/auth/admin/login", json={
            "email_or_id": settings.admin_email,
            "password": settings.admin_password,
        })
        self.assertEqual(admin_res.status_code, 200, admin_res.text)
        return {"Authorization": f"Bearer {admin_res.json()['access_token']}"}

    def test_unique_mobile_and_case_insensitive_email_enforced_across_roles(self):
        cust_mobile = "+919800001001"
        otp1 = self._verify_register_otp(cust_mobile)
        res1 = self.client.post("/api/auth/register", json={
            "mobile": cust_mobile,
            "purpose": "register",
            "otp": otp1,
            "name": "Ananya R",
            "email": "Ananya.Unique@example.test",
            "role": "customer",
            "location": "Coimbatore",
        })
        self.assertEqual(res1.status_code, 201, res1.text)

        # Duplicate mobile on register OTP send returns exact message & 409
        dup_mobile = self.client.post("/api/auth/otp/send", json={"mobile": cust_mobile, "purpose": "register"})
        self.assertEqual(dup_mobile.status_code, 409)
        self.assertEqual(dup_mobile.json()["detail"], "This mobile number is already registered. Please sign in using OTP.")

        # Case-insensitive email check endpoint detects duplicate
        check_dup = self.client.post("/api/auth/check-email", json={"email": "ananya.unique@EXAMPLE.TEST"})
        self.assertEqual(check_dup.status_code, 200)
        self.assertFalse(check_dup.json()["available"])

        # Worker registration cannot reuse Customer's normalized email
        worker_mobile = "+919800001002"
        otp2 = self._verify_register_otp(worker_mobile)
        dup_email_worker = self.client.post(
            "/api/auth/register/worker",
            data={
                "mobile": worker_mobile,
                "otp": otp2,
                "purpose": "register",
                "name": "Karthik S",
                "email": "ANANYA.UNIQUE@example.test",
                "location": "Coimbatore",
                "category": "Plumbing",
                "categories": json.dumps(["Plumbing"]),
                "id_document_type": "Aadhaar Card",
                "id_document_number": "123456789012",
            },
            files={"identity_document": ("id.pdf", io.BytesIO(PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(dup_email_worker.status_code, 409)
        self.assertIn("email", dup_email_worker.json()["detail"].lower())

        # Customer email must still be unique with a new mobile too
        cust_mobile_2 = "+919800001003"
        otp3 = self._verify_register_otp(cust_mobile_2)
        dup_email_cust = self.client.post("/api/auth/register", json={
            "mobile": cust_mobile_2,
            "purpose": "register",
            "otp": otp3,
            "name": "Other Customer",
            "email": "ananya.unique@example.test",
            "role": "customer",
        })
        self.assertEqual(dup_email_cust.status_code, 409)

        # Customer and worker can both register cleanly when email is omitted or empty
        cust_no_email = self.client.post("/api/auth/register", json={
            "mobile": cust_mobile_2,
            "purpose": "register",
            "otp": otp3,
            "name": "No Email Customer",
            "email": "",
            "role": "customer",
        })
        self.assertEqual(cust_no_email.status_code, 201, cust_no_email.text)
        self.assertIsNone(cust_no_email.json()["user"]["email"])

        worker_mobile_2 = "+919800001004"
        otp4 = self._verify_register_otp(worker_mobile_2)
        worker_no_email = self.client.post(
            "/api/auth/register/worker",
            data={
                "mobile": worker_mobile_2,
                "otp": otp4,
                "purpose": "register",
                "name": "No Email Worker",
                "location": "Coimbatore",
                "category": "Plumbing",
                "categories": json.dumps(["Plumbing"]),
                "id_document_type": "Aadhaar Card",
                "id_document_number": "998877665544",
            },
            files={"identity_document": ("id.pdf", io.BytesIO(PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(worker_no_email.status_code, 201, worker_no_email.text)
        self.assertIsNone(worker_no_email.json()["user"]["email"])

    def test_worker_registration_requires_documents_and_enforces_approval_gating(self):
        worker_mobile = "+919800002001"
        otp = self._verify_register_otp(worker_mobile)

        # Missing identity document is rejected by FastAPI validation
        missing_doc = self.client.post(
            "/api/auth/register/worker",
            data={
                "mobile": worker_mobile,
                "otp": otp,
                "purpose": "register",
                "name": "Prakash M",
                "email": "prakash.verify@example.test",
                "location": "Coimbatore",
                "category": "Plumbing",
                "categories": json.dumps(["Plumbing"]),
                "id_document_type": "Aadhaar Card",
                "id_document_number": "445566778899",
            },
        )
        self.assertEqual(missing_doc.status_code, 422)

        # Unsupported document type is rejected (415)
        bad_doc = self.client.post(
            "/api/auth/register/worker",
            data={
                "mobile": worker_mobile,
                "otp": otp,
                "purpose": "register",
                "name": "Prakash M",
                "email": "prakash.verify@example.test",
                "location": "Coimbatore",
                "category": "Plumbing",
                "categories": json.dumps(["Plumbing"]),
                "id_document_type": "Aadhaar Card",
                "id_document_number": "445566778899",
            },
            files={"identity_document": ("script.txt", io.BytesIO(b"hello"), "text/plain")},
        )
        self.assertEqual(bad_doc.status_code, 415)

        # Valid multipart worker registration with ID doc, additional doc, and profile photo
        reg = self.client.post(
            "/api/auth/register/worker",
            data={
                "mobile": worker_mobile,
                "otp": otp,
                "purpose": "register",
                "name": "Prakash M",
                "email": "prakash.verify@example.test",
                "location": "RS Puram, Coimbatore",
                "category": "Plumbing",
                "categories": json.dumps(["Plumbing", "Electrical"]),
                "skills": "Pipe fitting, leak repair",
                "experience_years": "4",
                "id_document_type": "Aadhaar Card",
                "id_document_number": "445566778899",
            },
            files={
                "identity_document": ("aadhaar.pdf", io.BytesIO(PDF_BYTES), "application/pdf"),
                "additional_document": ("license.png", io.BytesIO(PNG_BYTES), "image/png"),
                "profile_photo": ("avatar.jpg", io.BytesIO(JPG_BYTES), "image/jpeg"),
            },
        )
        self.assertEqual(reg.status_code, 201, reg.text)
        body = reg.json()
        worker_id = body["user"]["id"]
        worker_headers = {"Authorization": f"Bearer {body['access_token']}"}
        self.assertEqual(body["user"]["worker_profile"]["verification_status"], "Pending")
        self.assertFalse(body["user"]["worker_profile"]["is_available"])
        self.assertTrue(body["user"]["worker_profile"]["profile_photo_url"].endswith(f"/workers/{worker_id}/avatar"))

        # Pending worker cannot turn availability ON
        avail_denied = self.client.patch("/api/worker/availability", json={"is_available": True}, headers=worker_headers)
        self.assertEqual(avail_denied.status_code, 403)
        dash_pending = self.client.get("/api/worker/dashboard", headers=worker_headers)
        self.assertEqual(dash_pending.status_code, 200)
        self.assertFalse(dash_pending.json()["is_available"])
        self.assertEqual(dash_pending.json()["verification_status"], "Pending")

        # Customer discovery must not include Pending or Offline workers, and must not expose sensitive ID info
        disc_pending = self.client.get("/api/workers/discover")
        self.assertEqual(disc_pending.status_code, 200)
        self.assertNotIn(worker_id, {item["id"] for item in disc_pending.json()})

        # Admin sees full details & documents and cannot access without agency role
        admin_headers = self._admin_headers()
        forbidden_admin = self.client.get("/api/agency/workers", headers=worker_headers)
        self.assertEqual(forbidden_admin.status_code, 403)

        agency_list = self.client.get("/api/agency/workers", headers=admin_headers)
        self.assertEqual(agency_list.status_code, 200)
        target_worker = next(item for item in agency_list.json() if item["id"] == worker_id)
        self.assertEqual(target_worker["mobile"], worker_mobile)
        self.assertEqual(target_worker["email"], "prakash.verify@example.test")
        self.assertEqual(len(target_worker["documents"]), 2)
        self.assertEqual(target_worker["worker_profile"]["id_document_type"], "Aadhaar Card")
        self.assertEqual(target_worker["worker_profile"]["id_document_number"], "445566778899")

        # Primary identity document is ordered before additional documents regardless of sub-millisecond timestamp ties
        self.assertEqual(target_worker["documents"][0]["doc_kind"], "identity")
        identity_doc = next(doc for doc in target_worker["documents"] if doc["doc_kind"] == "identity")
        additional_doc = next(doc for doc in target_worker["documents"] if doc["doc_kind"] == "additional")

        # Customer / non-admin worker cannot view worker identity documents via admin endpoint
        doc_id = identity_doc["id"]
        doc_denied = self.client.get(f"/api/agency/workers/{worker_id}/documents/{doc_id}", headers=worker_headers)
        self.assertEqual(doc_denied.status_code, 403)

        # Admin can download/view both identity (PDF) and additional (PNG) documents with exact byte contents
        doc_ok = self.client.get(f"/api/agency/workers/{worker_id}/documents/{doc_id}", headers=admin_headers)
        self.assertEqual(doc_ok.status_code, 200)
        self.assertEqual(doc_ok.content, PDF_BYTES)

        add_ok = self.client.get(f"/api/agency/workers/{worker_id}/documents/{additional_doc['id']}", headers=admin_headers)
        self.assertEqual(add_ok.status_code, 200)
        self.assertEqual(add_ok.content, PNG_BYTES)

        # Admin rejection without reason fails 422
        empty_reject = self.client.patch(
            f"/api/agency/workers/{worker_id}/verification",
            json={"decision": "rejected", "reason": "   "},
            headers=admin_headers,
        )
        self.assertEqual(empty_reject.status_code, 422)

        # Admin rejects worker with reason -> remains Offline, cannot toggle ON
        reject_res = self.client.patch(
            f"/api/agency/workers/{worker_id}/verification",
            json={"decision": "rejected", "reason": "ID image blurry"},
            headers=admin_headers,
        )
        self.assertEqual(reject_res.status_code, 200, reject_res.text)
        self.assertEqual(reject_res.json()["verification_status"], "Rejected")
        self.assertFalse(reject_res.json()["is_available"])
        self.assertEqual(self.client.patch("/api/worker/availability", json={"is_available": True}, headers=worker_headers).status_code, 403)

        # Worker uploads clearer document and resubmits -> status becomes Pending
        upload_res = self.client.post(
            "/api/worker/document",
            data={"doc_kind": "identity", "document_type": "PAN Card"},
            files={"file": ("pan.png", io.BytesIO(PNG_BYTES), "image/png")},
            headers=worker_headers,
        )
        self.assertEqual(upload_res.status_code, 201)
        resubmit_res = self.client.post(
            "/api/worker/resubmit",
            data={"id_document_type": "PAN Card", "id_document_number": "ABCDE1234F"},
            headers=worker_headers,
        )
        self.assertEqual(resubmit_res.status_code, 200)
        self.assertEqual(resubmit_res.json()["worker_profile"]["verification_status"], "Pending")

        # Admin approves worker -> reviewed_by & reviewed_at stored -> worker can go Online
        approve_res = self.client.patch(
            f"/api/agency/workers/{worker_id}/verification",
            json={"decision": "approved", "reason": ""},
            headers=admin_headers,
        )
        self.assertEqual(approve_res.status_code, 200)
        self.assertEqual(approve_res.json()["verification_status"], "Approved")
        self.assertIsNotNone(approve_res.json()["reviewed_by"])
        self.assertIsNotNone(approve_res.json()["reviewed_at"])

        # Approved worker still Offline until explicitly switched ON
        self.assertNotIn(worker_id, {item["id"] for item in self.client.get("/api/workers/discover").json()})

        avail_on = self.client.patch("/api/worker/availability", json={"is_available": True}, headers=worker_headers)
        self.assertEqual(avail_on.status_code, 200)
        self.assertTrue(avail_on.json()["is_available"])

        # Now Approved + Online worker appears in customer discovery without exposing ID document fields
        discovered = self.client.get("/api/workers/discover").json()
        entry = next(item for item in discovered if item["id"] == worker_id)
        self.assertNotIn("id_document_number", entry)
        self.assertNotIn("documents", entry)
        self.assertIn(worker_id, {item["id"] for item in self.client.get("/api/professionals").json()})

        # Turning availability OFF hides worker from customer discovery
        self.assertEqual(self.client.patch("/api/worker/availability", json={"is_available": False}, headers=worker_headers).status_code, 200)
        self.assertNotIn(worker_id, {item["id"] for item in self.client.get("/api/workers/discover").json()})

        # If Approved+Online worker is later rejected/revoked, availability immediately resets to False
        self.client.patch("/api/worker/availability", json={"is_available": True}, headers=worker_headers)
        revoke = self.client.patch(
            f"/api/agency/workers/{worker_id}/verification",
            json={"decision": "rejected", "reason": "Policy review"},
            headers=admin_headers,
        )
        self.assertEqual(revoke.status_code, 200)
        self.assertFalse(revoke.json()["is_available"])
        self.assertNotIn(worker_id, {item["id"] for item in self.client.get("/api/workers/discover").json()})
