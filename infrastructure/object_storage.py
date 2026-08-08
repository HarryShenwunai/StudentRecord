"""Private object storage port with a safe local backend and S3/R2 adapter."""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from application.ports.media import ObjectStorage, ObjectStorageError, StoredObject


MAX_PRIVATE_MEDIA_BYTES = 50 * 1024 * 1024
IMAGE_MIME_EXTENSIONS = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
}


def _validate_image(data: bytes, mime_type: str, max_bytes: int = MAX_PRIVATE_MEDIA_BYTES) -> str:
    mime = (mime_type or "").split(";", 1)[0].strip().lower()
    if mime not in IMAGE_MIME_EXTENSIONS:
        raise ObjectStorageError("invalid_mime", "only supported image MIME types can be stored")
    if not data or len(data) > max_bytes:
        raise ObjectStorageError("invalid_size", "image size is outside the allowed range")
    signatures = {
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/gif": data.startswith((b"GIF87a", b"GIF89a")),
        "image/webp": len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    if not signatures[mime]:
        raise ObjectStorageError("invalid_image", "image bytes do not match their MIME type")
    return mime


class LocalPrivateStorage:
    backend = "local"

    def __init__(self, root: str | os.PathLike[str] | None = None, *, max_bytes: int = MAX_PRIVATE_MEDIA_BYTES) -> None:
        self.root = Path(root or os.environ.get("LOCAL_PRIVATE_MEDIA_DIR") or (Path.cwd() / "private-media"))
        self.root = self.root.expanduser().resolve()
        self.max_bytes = int(max_bytes)
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, object_key: str) -> Path:
        key = (object_key or "").replace("\\", "/")
        pure = PurePosixPath(key)
        if not key or pure.is_absolute() or ".." in pure.parts or any(part in {"", "."} for part in pure.parts):
            raise ObjectStorageError("invalid_key", "object key escapes private storage")
        candidate = (self.root / Path(*pure.parts)).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise ObjectStorageError("invalid_key", "object key escapes private storage") from exc
        return candidate

    def _new_key(self, mime_type: str) -> str:
        now = datetime.now(timezone.utc)
        suffix = IMAGE_MIME_EXTENSIONS[mime_type]
        return f"private/{now:%Y/%m}/{uuid.uuid4().hex}{suffix}"

    def put_bytes(self, data: bytes, *, mime_type: str, object_key: str | None = None,
                  retention_days: int | None = None) -> StoredObject:
        mime = _validate_image(data, mime_type, self.max_bytes)
        key = object_key or self._new_key(mime)
        target = self._safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".upload-", dir=str(target.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, target)
        finally:
            try:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
            except OSError:
                pass
        retention = None
        if retention_days is not None:
            retention = datetime.now(timezone.utc) + timedelta(days=max(1, int(retention_days)))
        return StoredObject(key, str(target), mime, len(data), hashlib.sha256(data).hexdigest(), retention)

    def read_bytes(self, object_key: str, *, max_bytes: int | None = None) -> bytes:
        path = self._safe_path(object_key)
        if not path.is_file():
            raise ObjectStorageError("not_found", "private object does not exist")
        if max_bytes is not None and path.stat().st_size > int(max_bytes):
            raise ObjectStorageError("size_limit", "private object exceeds read limit")
        return path.read_bytes()

    def delete(self, object_key: str) -> None:
        path = self._safe_path(object_key)
        try:
            path.unlink()
        except FileNotFoundError:
            return

    # Small verb aliases keep the storage port convenient for integrations
    # without exposing filesystem paths to callers.
    write = put_bytes
    read = read_bytes
    remove = delete


class S3ObjectStorage:
    """S3-compatible R2 adapter; all failures become stable storage errors."""

    backend = "r2"

    def __init__(self, *, client: Any | None = None, bucket: str | None = None,
                 endpoint_url: str | None = None) -> None:
        self.bucket = bucket or (os.environ.get("R2_BUCKET") or os.environ.get("S3_BUCKET") or "").strip()
        self.endpoint_url = endpoint_url or (os.environ.get("R2_ENDPOINT_URL") or "").strip()
        self.client = client

    @property
    def configured(self) -> bool:
        return bool(self.client or (self.endpoint_url and self.bucket and os.environ.get("R2_ACCESS_KEY_ID") and os.environ.get("R2_SECRET_ACCESS_KEY")))

    def check_connectivity(self) -> dict[str, bool]:
        """Bounded bucket probe; never returns endpoint or credential data."""
        if not self.configured:
            return {"ok": False}
        try:
            self._client().head_bucket(Bucket=self.bucket)
            return {"ok": True}
        except Exception:
            return {"ok": False}

    def _client(self):
        if self.client is not None:
            return self.client
        if not self.configured:
            raise ObjectStorageError("not_configured", "external object storage is not configured")
        try:
            import boto3
            from botocore.config import Config
            self.client = boto3.client(
                "s3", endpoint_url=self.endpoint_url,
                aws_access_key_id=os.environ.get("R2_ACCESS_KEY_ID"),
                aws_secret_access_key=os.environ.get("R2_SECRET_ACCESS_KEY"),
                region_name=os.environ.get("R2_REGION") or "auto",
                config=Config(
                    connect_timeout=5,
                    read_timeout=5,
                    retries={"max_attempts": 1, "mode": "standard"},
                ),
            )
            return self.client
        except Exception as exc:  # pragma: no cover - environment-specific
            raise ObjectStorageError("not_configured", "external object storage client is unavailable") from exc

    def put_bytes(self, data: bytes, *, mime_type: str, object_key: str | None = None,
                  retention_days: int | None = None) -> StoredObject:
        mime = _validate_image(data, mime_type)
        key = object_key or f"private/{uuid.uuid4().hex}{IMAGE_MIME_EXTENSIONS[mime]}"
        try:
            self._client().put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime)
        except ObjectStorageError:
            raise
        except Exception as exc:
            raise ObjectStorageError("storage_error", "external object storage request failed") from exc
        retention = datetime.now(timezone.utc) + timedelta(days=max(1, int(retention_days))) if retention_days else None
        return StoredObject(key, key, mime, len(data), hashlib.sha256(data).hexdigest(), retention)

    def read_bytes(self, object_key: str, *, max_bytes: int | None = None) -> bytes:
        if not object_key or ".." in PurePosixPath(object_key).parts:
            raise ObjectStorageError("invalid_key", "invalid external object key")
        try:
            body = self._client().get_object(Bucket=self.bucket, Key=object_key)["Body"]
            # Request at most one byte beyond the application bound so a
            # remote object can never force an unbounded download.
            limit = int(max_bytes) if max_bytes is not None else None
            data = body.read(limit + 1 if limit is not None else None)
            if max_bytes is not None and len(data) > int(max_bytes):
                raise ObjectStorageError("size_limit", "private object exceeds read limit")
            return data
        except ObjectStorageError:
            raise
        except Exception as exc:
            raise ObjectStorageError("not_found", "private object does not exist") from exc

    def delete(self, object_key: str) -> None:
        try:
            self._client().delete_object(Bucket=self.bucket, Key=object_key)
        except ObjectStorageError:
            raise
        except Exception as exc:
            raise ObjectStorageError("storage_error", "external object deletion failed") from exc


R2ObjectStorage = S3ObjectStorage
S3R2ObjectStorage = S3ObjectStorage


def build_object_storage(choice: str | None = None) -> ObjectStorage:
    # Local private storage is the safe development/default path.  External
    # R2/S3 is opt-in through an explicit preference or deployment env.
    selected = choice or os.environ.get("MEDIA_STORAGE_BACKEND") or "local"
    if selected == "local":
        return LocalPrivateStorage()
    if selected in {"r2", "s3", "external"}:
        return S3ObjectStorage()
    raise ObjectStorageError("unsupported_backend", "unsupported object storage backend")


def capability_state() -> dict[str, bool | str]:
    storage = S3ObjectStorage()
    vision_ready = bool(
        (os.environ.get("PHOTO_GRADE_API_BASE_URL") or "").strip()
        and (os.environ.get("PHOTO_GRADE_API_MODEL") or "").strip()
        and (os.environ.get("PHOTO_GRADE_API_KEY") or "").strip()
    )
    return {
        "external_storage_ready": storage.configured,
        "external_storage_configured": storage.configured,
        "vision_ready": vision_ready,
        "local_available": True,
    }
