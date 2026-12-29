from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from app.core.config import settings
from app.services import storage


class Phase6StorageTests(unittest.TestCase):
    def test_local_fallback_stores_and_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(settings, "s3_bucket", ""), \
                 patch.object(settings, "upload_dir", tmpdir):
                self.assertEqual(storage.get_storage_status(), {"mode": "local", "bucket_configured": False})
                key = storage.store_object("doc-abc.png", b"\x89PNG\r\n\x1a\n", "image/png")
                self.assertEqual(key, "doc-abc.png")
                self.assertTrue((Path(tmpdir) / key).exists())
                self.assertIsNone(storage.generate_signed_url(key))
                with self.assertRaises(ValueError):
                    storage.store_object("..", b"bad", "text/plain")

    def test_s3_upload_presigned_url_and_credential_free_status(self):
        fake_client = MagicMock()
        fake_client.generate_presigned_url.return_value = "https://r2.example.invalid/doc-abc.png?sig=1"
        fake_boto = MagicMock()
        fake_boto.client.return_value = fake_client

        with patch.object(storage, "boto3", fake_boto), \
             patch.object(settings, "s3_bucket", "daily-utility-media"), \
             patch.object(settings, "s3_access_key_id", "AKIA_TEST_ID"), \
             patch.object(settings, "s3_secret_access_key", "TOP_SECRET_VALUE"), \
             patch.object(settings, "s3_endpoint_url", "https://r2.example.invalid"):
            self.assertTrue(storage.is_s3_enabled())
            key = storage.store_object("doc-abc.png", b"img-bytes", "image/png")
            self.assertEqual(key, "doc-abc.png")
            fake_client.put_object.assert_called_once()
            url = storage.generate_signed_url(key, expires_in=120)
            self.assertTrue(url.startswith("https://"))
            status = storage.get_storage_status()
            self.assertEqual(status, {"mode": "s3", "bucket_configured": True})
            self.assertNotIn("TOP_SECRET_VALUE", str(status))
            self.assertNotIn("AKIA_TEST_ID", str(status))


if __name__ == "__main__":
    unittest.main()
