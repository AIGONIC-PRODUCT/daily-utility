"""S3-compatible object storage adapter with safe local-disk fallback.

Supports AWS S3, Cloudflare R2, MinIO, and any S3-compatible endpoint when
S3_BUCKET, S3_ACCESS_KEY_ID, and S3_SECRET_ACCESS_KEY are configured. Existing
local disk uploads under UPLOAD_DIR continue working unchanged when unset.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.config import settings

try:
    import boto3  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    boto3 = None  # type: ignore


def is_s3_enabled() -> bool:
    return bool(
        boto3 is not None
        and (settings.s3_bucket or "").strip()
        and (settings.s3_access_key_id or "").strip()
        and (settings.s3_secret_access_key or "").strip()
    )


def _safe_key(key: str) -> str:
    clean = Path(str(key or "")).name
    if not clean or clean in {".", ".."} or "/" in clean or "\\" in clean:
        raise ValueError("Invalid storage object key")
    return clean


def _create_s3_client() -> Any:
    kwargs: dict[str, Any] = {
        "aws_access_key_id": settings.s3_access_key_id,
        "aws_secret_access_key": settings.s3_secret_access_key,
        "region_name": settings.s3_region or "auto",
    }
    if (settings.s3_endpoint_url or "").strip():
        kwargs["endpoint_url"] = settings.s3_endpoint_url.strip()
    return boto3.client("s3", **kwargs)


def store_object(key: str, content: bytes, content_type: str) -> str:
    """Store bytes in S3 (when configured) or local UPLOAD_DIR. Returns object key."""
    safe = _safe_key(key)
    if is_s3_enabled():
        client = _create_s3_client()
        client.put_object(
            Bucket=settings.s3_bucket.strip(),
            Key=safe,
            Body=content,
            ContentType=content_type,
            CacheControl="private, max-age=300",
        )
        return safe
    dest = Path(settings.upload_dir).resolve() / safe
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return safe


def generate_signed_url(key: str, expires_in: int | None = None) -> str | None:
    """Generate a short-lived presigned GET URL for private files when S3 is enabled."""
    if not is_s3_enabled():
        return None
    safe = _safe_key(key)
    ttl = max(30, min(3600, int(expires_in or settings.s3_presigned_url_expire_seconds or 300)))
    client = _create_s3_client()
    return str(
        client.generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.s3_bucket.strip(), "Key": safe},
            ExpiresIn=ttl,
        )
    )


def get_storage_status() -> dict[str, Any]:
    """Return credential-free storage backend status."""
    bucket_set = bool((settings.s3_bucket or "").strip())
    return {
        "mode": "s3" if is_s3_enabled() else "local",
        "bucket_configured": bucket_set,
    }
