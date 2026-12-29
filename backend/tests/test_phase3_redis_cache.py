import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.session import Base, get_db
from app.main import app
from app.models import PromotionalCampaign, Service, ServiceCategory
from app.services import redis_cache


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    def get(self, key: str):
        return self.store.get(key)

    def setex(self, key: str, _ttl: int, value: str):
        self.store[key] = value

    def delete(self, *keys: str):
        for k in keys:
            self.store.pop(k, None)

    def scan_iter(self, match: str = "*", count: int = 100):
        prefix = match.rstrip("*")
        return [k for k in list(self.store.keys()) if k.startswith(prefix)]

    def ping(self):
        return True


class Phase3RedisCacheTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.Session = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)
        Base.metadata.create_all(bind=self.engine)
        with self.Session() as db:
            db.add(ServiceCategory(name="Plumbing", slug="plumbing", description="Pipes", image_key="plumber.webp", sort_order=1, active=True))
            db.add(Service(name="Leak Fix", category="Plumbing", worker_category="Plumbing", description="Fix leak", base_price=299, duration="1 hr", active=True))
            db.add(PromotionalCampaign(title="Summer Offer", subtitle="Save", badge="OFF", discount_text="10%", target_category="Plumbing", active=True))
            db.commit()

        def override_get_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        self._prev = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.fake_redis = _FakeRedis()

    def tearDown(self):
        if self._prev is not None:
            app.dependency_overrides[get_db] = self._prev
        else:
            app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def test_catalog_cache_hit_and_invalidation(self):
        with patch.object(redis_cache, "get_redis_client", return_value=self.fake_redis):
            r1 = self.client.get("/api/categories")
            self.assertEqual(r1.status_code, 200)
            self.assertIn(redis_cache.CATEGORIES_KEY, self.fake_redis.store)

            r2 = self.client.get("/api/campaigns")
            self.assertEqual(r2.status_code, 200)
            self.assertIn(redis_cache.CAMPAIGNS_KEY, self.fake_redis.store)

            r3 = self.client.get("/api/services?category=Plumbing")
            self.assertEqual(r3.status_code, 200)
            svc_key = redis_cache.services_cache_key(q=None, category="Plumbing", subcategory=None)
            self.assertIn(svc_key, self.fake_redis.store)

            redis_cache.invalidate_catalog_cache()
            self.assertNotIn(redis_cache.CATEGORIES_KEY, self.fake_redis.store)
            self.assertNotIn(redis_cache.CAMPAIGNS_KEY, self.fake_redis.store)
            self.assertNotIn(svc_key, self.fake_redis.store)

    def test_redis_failure_falls_back_to_postgres(self):
        class _BrokenRedis:
            def get(self, _k):
                raise ConnectionError("redis down")

            def setex(self, _k, _t, _v):
                raise ConnectionError("redis down")

            def ping(self):
                raise ConnectionError("redis down")

        with patch.object(settings, "redis_enabled", True), \
             patch.object(settings, "redis_url", "redis://redis:6379/0"), \
             patch.object(redis_cache, "get_redis_client", return_value=_BrokenRedis()):
            res = self.client.get("/api/categories")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(len(res.json()), 1)
            health = redis_cache.check_redis_health()
            self.assertEqual(health, {"enabled": True, "reachable": False, "latency_ms": None})

    def test_redis_health_does_not_leak_url(self):
        with patch.object(settings, "redis_enabled", True), \
             patch.object(settings, "redis_url", "redis://:supersecret@redis:6379/0"), \
             patch.object(redis_cache, "get_redis_client", return_value=self.fake_redis):
            health = redis_cache.check_redis_health()
            self.assertTrue(health["reachable"])
            self.assertNotIn("supersecret", str(health))
            self.assertNotIn("redis://", str(health))


if __name__ == "__main__":
    unittest.main()
