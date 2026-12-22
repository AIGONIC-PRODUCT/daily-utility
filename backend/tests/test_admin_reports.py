from io import BytesIO
import re
import unittest
import xml.etree.ElementTree as ET
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_db
from app.core.security import create_access_token, hash_password
from app.db.session import Base
from app.main import app
from app.models import User, WorkerProfile, WorkerServiceCategory


class AdminReportsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)

        self.admin = User(
            id="agency-admin-1",
            name="Operations Admin",
            email="admin@dailyutility.local",
            mobile="+919900000001",
            role="agency",
            password_hash=hash_password("AdminPass123!"),
            is_verified=True,
            is_active=True,
        )
        self.customer_a = User(
            id="cust-1",
            name="Ananya Krishnamoorthy Subramanian",
            email="ananya.very.long.customer.address@dailyutility-example.com",
            mobile="+919876543210",
            role="customer",
            password_hash=hash_password("CustomerSecret!"),
            is_verified=True,
            is_active=True,
        )
        self.customer_b = User(
            id="cust-2",
            name="Karthik Raja",
            email="karthik@example.com",
            mobile="+919876543211",
            role="customer",
            password_hash=hash_password("CustomerSecret2!"),
            is_verified=False,
            is_active=False,
        )
        self.worker_a = User(
            id="work-1",
            name="Senthilnathan Periyasamy",
            email="senthil.plumbing.specialist@dailyutility-example.com",
            mobile="+919789012345",
            role="worker",
            password_hash=hash_password("WorkerSecret!"),
            is_verified=True,
            is_active=True,
        )
        self.worker_b = User(
            id="work-2",
            name="Meenakshi Sundaram",
            email="meenakshi@example.com",
            mobile="+919789012346",
            role="worker",
            password_hash=hash_password("WorkerSecret2!"),
            is_verified=False,
            is_active=True,
        )
        self.db.add_all([
            self.admin,
            self.customer_a,
            self.customer_b,
            self.worker_a,
            self.worker_b,
            WorkerProfile(
                user_id=self.worker_a.id,
                category="Plumbing",
                location="Chennai",
                verification_status="Approved",
                is_available=True,
            ),
            WorkerServiceCategory(worker_id=self.worker_a.id, category="Plumbing"),
            WorkerServiceCategory(worker_id=self.worker_a.id, category="Electrical"),
            WorkerProfile(
                user_id=self.worker_b.id,
                category="Carpentry",
                location="Coimbatore",
                verification_status="Pending",
                is_available=False,
            ),
        ])
        self.db.commit()

        def _override_db():
            yield self.db

        app.dependency_overrides[get_db] = _override_db
        self.client = TestClient(app)
        self.admin_headers = {"Authorization": f"Bearer {create_access_token(self.admin.id, 'agency')}"}
        self.customer_headers = {"Authorization": f"Bearer {create_access_token(self.customer_a.id, 'customer')}"}
        self.worker_headers = {"Authorization": f"Bearer {create_access_token(self.worker_a.id, 'worker')}"}

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        self.db.close()

    def test_report_endpoints_require_authenticated_admin(self):
        for path in [
            "/api/agency/reports/users",
            "/api/agency/reports/workers",
            "/api/agency/reports/users/export?format=xlsx",
            "/api/agency/reports/workers/export?format=pdf",
        ]:
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.client.get(path, headers=self.customer_headers).status_code, 403)
            self.assertEqual(self.client.get(path, headers=self.worker_headers).status_code, 403)

    def test_user_and_worker_reports_are_strictly_separated_and_safe(self):
        user_res = self.client.get("/api/agency/reports/users", headers=self.admin_headers)
        self.assertEqual(user_res.status_code, 200)
        user_payload = user_res.json()
        self.assertEqual(user_payload["total"], 2)
        user_ids = {r["id"] for r in user_payload["records"]}
        self.assertEqual(user_ids, {"cust-1", "cust-2"})
        for row in user_payload["records"]:
            self.assertNotIn("password_hash", row)
            self.assertNotIn("password", row)

        worker_res = self.client.get("/api/agency/reports/workers", headers=self.admin_headers)
        self.assertEqual(worker_res.status_code, 200)
        worker_payload = worker_res.json()
        self.assertEqual(worker_payload["total"], 2)
        worker_by_id = {r["id"]: r for r in worker_payload["records"]}
        self.assertEqual(set(worker_by_id.keys()), {"work-1", "work-2"})
        self.assertIn("Plumbing", worker_by_id["work-1"]["service_category"])
        self.assertIn("Electrical", worker_by_id["work-1"]["service_category"])
        self.assertEqual(worker_by_id["work-1"]["approval_status"], "Approved")
        self.assertEqual(worker_by_id["work-1"]["availability_status"], "Available")
        self.assertEqual(worker_by_id["work-2"]["approval_status"], "Pending")
        self.assertEqual(worker_by_id["work-2"]["availability_status"], "Offline")
        for row in worker_payload["records"]:
            self.assertNotIn("password_hash", row)

    def _read_xlsx_rows(self, content: bytes) -> list[list[str]]:
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        with zipfile.ZipFile(BytesIO(content), "r") as zf:
            self.assertIn("xl/worksheets/sheet1.xml", zf.namelist())
            root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        parsed_rows: list[list[str]] = []
        for row_el in root.findall(".//s:sheetData/s:row", ns):
            cells = ["".join(t.text or "" for t in cell.findall(".//s:t", ns)) for cell in row_el.findall("s:c", ns)]
            parsed_rows.append(cells)
        return parsed_rows

    def test_excel_exports_generate_valid_separated_workbooks(self):
        user_xlsx = self.client.get("/api/agency/reports/users/export?format=xlsx", headers=self.admin_headers)
        self.assertEqual(user_xlsx.status_code, 200)
        self.assertIn("User_Report.xlsx", user_xlsx.headers.get("content-disposition", ""))
        u_rows = self._read_xlsx_rows(user_xlsx.content)
        self.assertEqual(u_rows[2][0], "User ID")
        exported_user_ids = {r[0] for r in u_rows[3:]}
        self.assertEqual(exported_user_ids, {"cust-1", "cust-2"})

        worker_xlsx = self.client.get("/api/agency/reports/workers/export?format=xlsx", headers=self.admin_headers)
        self.assertEqual(worker_xlsx.status_code, 200)
        self.assertIn("Worker_Report.xlsx", worker_xlsx.headers.get("content-disposition", ""))
        w_rows = self._read_xlsx_rows(worker_xlsx.content)
        self.assertEqual(w_rows[2][0], "Worker ID")
        self.assertEqual(w_rows[2][4], "Service Category")
        exported_worker_ids = {r[0] for r in w_rows[3:]}
        self.assertEqual(exported_worker_ids, {"work-1", "work-2"})

    def test_pdf_exports_support_multipage_reports(self):
        # Seed additional rows so PDF naturally spans multiple landscape pages
        for idx in range(55):
            u = User(
                id=f"bulk-cust-{idx}",
                name=f"Bulk Customer Number {idx} With Extended Full Name",
                email=f"bulk.customer.number.{idx}@dailyutility-longdomain.example.com",
                mobile=f"+91910000{idx:04d}",
                role="customer",
                is_verified=bool(idx % 2),
                is_active=True,
            )
            w = User(
                id=f"bulk-work-{idx}",
                name=f"Bulk Worker Number {idx} With Extended Full Name",
                email=f"bulk.worker.number.{idx}@dailyutility-longdomain.example.com",
                mobile=f"+91920000{idx:04d}",
                role="worker",
                is_verified=True,
                is_active=True,
            )
            self.db.add_all([
                u,
                w,
                WorkerProfile(
                    user_id=w.id,
                    category="Home Cleaning",
                    location="Chennai",
                    verification_status="Approved",
                    is_available=bool(idx % 2),
                ),
            ])
        self.db.commit()

        user_pdf = self.client.get("/api/agency/reports/users/export?format=pdf", headers=self.admin_headers)
        self.assertEqual(user_pdf.status_code, 200)
        self.assertEqual(user_pdf.headers.get("content-type"), "application/pdf")
        self.assertIn("User_Report.pdf", user_pdf.headers.get("content-disposition", ""))
        self.assertTrue(user_pdf.content.startswith(b"%PDF-"))
        self.assertGreater(len(re.findall(rb"/Type\s*/Page\b", user_pdf.content)), 1)

        worker_pdf = self.client.get("/api/agency/reports/workers/export?format=pdf", headers=self.admin_headers)
        self.assertEqual(worker_pdf.status_code, 200)
        self.assertEqual(worker_pdf.headers.get("content-type"), "application/pdf")
        self.assertIn("Worker_Report.pdf", worker_pdf.headers.get("content-disposition", ""))
        self.assertTrue(worker_pdf.content.startswith(b"%PDF-"))
        self.assertGreater(len(re.findall(rb"/Type\s*/Page\b", worker_pdf.content)), 1)
