import logging
from pathlib import Path
import unittest
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.db.session import _install_slow_query_monitor, get_db_pool_status
from app.main import app


BACKEND_DIR = Path(__file__).resolve().parents[1]


class Phase2PostgresOptimizationTests(unittest.TestCase):
    def test_0015_indexes_migration_is_idempotent(self):
        import importlib.util

        mig_path = BACKEND_DIR / "migrations" / "versions" / "0015_phase2_postgres_indexes.py"
        spec = importlib.util.spec_from_file_location("mig_0015", mig_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        tmp_db = BACKEND_DIR / "test_phase2_idx.db"
        if tmp_db.exists():
            tmp_db.unlink()
        try:
            eng = create_engine(f"sqlite:///{tmp_db}")
            from app.db.session import Base
            import app.models  # noqa: F401
            Base.metadata.create_all(bind=eng)

            from alembic.runtime.migration import MigrationContext
            from alembic.operations import Operations

            with eng.begin() as conn:
                ctx = MigrationContext.configure(conn)
                ops = Operations(ctx)
                with patch.object(mod, "op", ops):
                    mod.upgrade()
                    # Re-run to confirm idempotency
                    mod.upgrade()

            insp = inspect(eng)
            otp_indexes = {i["name"] for i in insp.get_indexes("otp_codes")}
            booking_indexes = {i["name"] for i in insp.get_indexes("bookings")}
            notif_indexes = {i["name"] for i in insp.get_indexes("notifications")}
            self.assertIn("ix_otp_codes_lookup", otp_indexes)
            self.assertIn("ix_bookings_customer_created", booking_indexes)
            self.assertIn("ix_bookings_worker_status_sched", booking_indexes)
            self.assertIn("ix_notifications_user_read_created", notif_indexes)

            with eng.begin() as conn:
                ctx = MigrationContext.configure(conn)
                ops = Operations(ctx)
                with patch.object(mod, "op", ops):
                    mod.downgrade()

            insp_after = inspect(eng)
            self.assertNotIn("ix_otp_codes_lookup", {i["name"] for i in insp_after.get_indexes("otp_codes")})
            eng.dispose()
        finally:
            if tmp_db.exists():
                tmp_db.unlink()

    def test_slow_query_monitor_does_not_leak_parameters(self):
        eng = create_engine("sqlite:///:memory:")
        _install_slow_query_monitor(eng, threshold_ms=0.0001)
        secret_value = "SUPER_SECRET_PASSWORD_999"
        with self.assertLogs("daily_utility.db", level=logging.WARNING) as captured:
            with eng.connect() as conn:
                conn.execute(text("SELECT :val"), {"val": secret_value})
        joined = "\n".join(captured.output)
        self.assertIn("Slow SQL query", joined)
        self.assertNotIn(secret_value, joined)
        eng.dispose()

    def test_pool_status_and_health_endpoint_are_credential_free(self):
        status_info = get_db_pool_status()
        self.assertIn("mode", status_info)
        client = TestClient(app)
        res = client.get("/api/health")
        # In unit test env DB may be SQLite/connected; never expose URLs/credentials
        self.assertNotIn("postgresql://", res.text)
        self.assertNotIn("password", res.text.lower())


if __name__ == "__main__":
    unittest.main()
