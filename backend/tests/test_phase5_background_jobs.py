import asyncio
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.session import Base
from app.jobs import queue, tasks
from app.models import Booking, Notification, OtpCode, Service, User
from app.services import redis_cache


class _FakePipe:
    def __init__(self, store: dict[str, list[str]]):
        self.store = store
        self.ops = []

    def lpush(self, key: str, value: str):
        self.ops.append(("lpush", key, value))

    def ltrim(self, key: str, start: int, end: int):
        self.ops.append(("ltrim", key, start, end))

    def execute(self):
        for op in self.ops:
            if op[0] == "lpush":
                self.store.setdefault(op[1], []).insert(0, op[2])
            elif op[0] == "ltrim":
                self.store[op[1]] = self.store.get(op[1], [])[op[2]: op[3] + 1]


class _FakeQueueRedis:
    def __init__(self):
        self.lists: dict[str, list[str]] = {}

    def pipeline(self):
        return _FakePipe(self.lists)

    def zcard(self, _key: str):
        return 2

    def llen(self, key: str):
        return len(self.lists.get(key, []))


class Phase5BackgroundJobsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.Session = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)
        Base.metadata.create_all(bind=self.engine)

    def tearDown(self):
        self.engine.dispose()

    def test_cleanup_expired_otp_records_preserves_recent_rows(self):
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add_all([
                OtpCode(mobile="+919999999991", purpose="login", code_hash="h1", expires_at=now - timedelta(days=10), created_at=now - timedelta(days=10), consumed=True),
                OtpCode(mobile="+919999999992", purpose="login", code_hash="h2", expires_at=now + timedelta(minutes=5), created_at=now, consumed=False),
            ])
            db.commit()

        with patch.object(tasks, "SessionLocal", self.Session):
            res = asyncio.run(tasks.cleanup_expired_otp_records_job({}))
        self.assertEqual(res["deleted"], 1)
        with self.Session() as db:
            remaining = db.scalars(select(OtpCode)).all()
            self.assertEqual(len(remaining), 1)
            self.assertEqual(remaining[0].mobile, "+919999999992")

    def test_scheduled_booking_reminder_is_idempotent_and_skips_cancelled(self):
        with self.Session() as db:
            cust = User(name="Priya", mobile="+919999999991", role="customer", is_verified=True, is_active=True)
            svc = Service(name="Plumbing", category="Plumbing", worker_category="Plumbing", description="Fix", base_price=299, duration="1h", active=True)
            db.add_all([cust, svc])
            db.flush()
            active = Booking(code="WC-101", customer_id=cust.id, service_id=svc.id, address="Addr", status="assigned", base_amount=299, scheduled_at=datetime.now(timezone.utc) + timedelta(hours=2))
            cancelled = Booking(code="WC-102", customer_id=cust.id, service_id=svc.id, address="Addr", status="cancelled", base_amount=299, scheduled_at=datetime.now(timezone.utc) + timedelta(hours=2))
            db.add_all([active, cancelled])
            db.commit()
            active_id, cancelled_id = active.id, cancelled.id

        with patch.object(tasks, "SessionLocal", self.Session):
            r1 = asyncio.run(tasks.scheduled_booking_reminder_job({}, active_id))
            r2 = asyncio.run(tasks.scheduled_booking_reminder_job({}, active_id))
            r3 = asyncio.run(tasks.scheduled_booking_reminder_job({}, cancelled_id))
        self.assertEqual(r1["status"], "sent")
        self.assertEqual(r2["status"], "already_sent")
        self.assertEqual(r3["status"], "skipped")

        with self.Session() as db:
            self.assertEqual(len(db.scalars(select(Notification)).all()), 1)

    def test_dead_letter_and_queue_status_are_pii_free(self):
        fake = _FakeQueueRedis()
        with patch.object(settings, "redis_enabled", True), \
             patch.object(settings, "redis_url", "redis://redis:6379/0"), \
             patch.object(redis_cache, "get_redis_client", return_value=fake):
            queue.record_dead_letter("deliver_notification_job", "job-1", "TimeoutError")
            status = queue.get_queue_status()
            self.assertEqual(status, {"enabled": True, "queued_jobs": 2, "dead_letter_count": 1})
            entry = json.loads(fake.lists[queue.DEAD_LETTER_KEY][0])
            self.assertEqual(entry["job_name"], "deliver_notification_job")
            self.assertEqual(entry["error_type"], "TimeoutError")

    def test_enqueue_falls_back_gracefully_without_redis(self):
        with patch.object(settings, "redis_enabled", False):
            res = asyncio.run(queue.enqueue_job("deliver_notification_job", "n-1"))
            self.assertIsNone(res)


if __name__ == "__main__":
    unittest.main()
