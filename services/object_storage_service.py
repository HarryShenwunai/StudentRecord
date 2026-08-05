"""Private Cloudflare R2 (S3-compatible) helpers for wrong-notebook images.

Flask never receives full image bodies. Confirmations use HEAD plus a
32-byte Range GET for WebP magic only. Presigned URLs are short-lived and
are never persisted in the database.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

_logger = logging.getLogger(__name__)

WEBP_CONTENT_TYPE = "image/webp"
PUT_TTL_SECONDS = 600
GET_VIEW_TTL_SECONDS = 600
GET_AI_TTL_SECONDS = 1200
MAGIC_BYTES = 32
MAX_IMAGE_BYTES = 5 * 1024 * 1024

# Stable error codes for callers (never expose SDK/credentials).
ERR_NOT_CONFIGURED = "storage_not_configured"
ERR_OBJECT_MISSING = "object_missing"
ERR_INVALID_CONTENT_TYPE = "invalid_content_type"
ERR_SIZE_INVALID = "size_invalid"
ERR_INVALID_MAGIC = "invalid_magic"
ERR_TEMPORARY = "storage_temporary_error"
ERR_SIGN = "storage_sign_error"


@dataclass
class ObjectHeadResult:
    content_type: str
    content_length: int
    etag: str


@dataclass
class PresignPutResult:
    upload_url: str
    headers: Dict[str, str]
    expires_at: datetime


class ObjectStorageError(Exception):
    """Normalized object-storage failure with a stable ``code``."""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = (message or "")[:500]
        super().__init__(self.message or code)


_client: Any = None
_client_key: Optional[Tuple[str, str, str, str]] = None


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def is_configured() -> bool:
    return bool(
        _env("R2_ENDPOINT_URL")
        and _env("R2_ACCESS_KEY_ID")
        and _env("R2_SECRET_ACCESS_KEY")
        and _env("R2_BUCKET")
    )


def _bucket() -> str:
    return _env("R2_BUCKET")


def _region() -> str:
    return _env("R2_REGION") or "auto"


def _reset_client_for_tests() -> None:
    """Drop cached client (unit tests only)."""
    global _client, _client_key
    _client = None
    _client_key = None


def _get_client() -> Any:
    """Lazy-init and reuse one S3-compatible client."""
    global _client, _client_key
    if not is_configured():
        raise ObjectStorageError(ERR_NOT_CONFIGURED, "对象存储未配置")

    endpoint = _env("R2_ENDPOINT_URL")
    access = _env("R2_ACCESS_KEY_ID")
    secret = _env("R2_SECRET_ACCESS_KEY")
    region = _region()
    key = (endpoint, access, secret, region)
    if _client is not None and _client_key == key:
        return _client

    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:  # pragma: no cover
        raise ObjectStorageError(
            ERR_NOT_CONFIGURED, "未安装 boto3，请执行：pip install boto3"
        ) from exc

    _client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access,
        aws_secret_access_key=secret,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    )
    _client_key = key
    return _client


def _sanitize_sdk_message(exc: BaseException) -> str:
    """Strip credentials and query strings from exception text."""
    text = str(exc) or type(exc).__name__
    lowered = text.lower()
    for needle in ("secret", "credential", "signature=", "x-amz-", "authorization"):
        if needle in lowered:
            return "对象存储暂时不可用"
    return text[:200]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def is_webp_magic(header: bytes) -> bool:
    """True when ``header`` starts with RIFF....WEBP."""
    if len(header) < 12:
        return False
    return header[0:4] == b"RIFF" and header[8:12] == b"WEBP"


def generate_presigned_put(
    object_key: str,
    *,
    expires_in: int = PUT_TTL_SECONDS,
    client: Any = None,
) -> PresignPutResult:
    """Presign a PUT that requires ``Content-Type: image/webp`` and ``If-None-Match: *``."""
    http = client if client is not None else _get_client()
    ttl = max(60, int(expires_in))
    try:
        url = http.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": _bucket(),
                "Key": object_key,
                "ContentType": WEBP_CONTENT_TYPE,
                "IfNoneMatch": "*",
            },
            ExpiresIn=ttl,
            HttpMethod="PUT",
        )
    except Exception as exc:  # noqa: BLE001
        _logger.warning("wrong_notebook.storage_sign_put_failed code=%s", ERR_SIGN)
        raise ObjectStorageError(ERR_SIGN, _sanitize_sdk_message(exc)) from exc

    return PresignPutResult(
        upload_url=url,
        headers={
            "Content-Type": WEBP_CONTENT_TYPE,
            "If-None-Match": "*",
        },
        expires_at=_utc_now() + timedelta(seconds=ttl),
    )


def generate_presigned_get(
    object_key: str,
    *,
    expires_in: int = GET_VIEW_TTL_SECONDS,
    client: Any = None,
) -> str:
    """Presign a short-lived GET URL (never store the result)."""
    http = client if client is not None else _get_client()
    ttl = max(60, int(expires_in))
    try:
        return http.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": _bucket(),
                "Key": object_key,
                "ResponseContentType": WEBP_CONTENT_TYPE,
                "ResponseContentDisposition": "inline",
            },
            ExpiresIn=ttl,
            HttpMethod="GET",
        )
    except Exception as exc:  # noqa: BLE001
        _logger.warning("wrong_notebook.storage_sign_get_failed code=%s", ERR_SIGN)
        raise ObjectStorageError(ERR_SIGN, _sanitize_sdk_message(exc)) from exc


def head_object(
    object_key: str,
    *,
    client: Any = None,
) -> ObjectHeadResult:
    """HEAD metadata for an object."""
    http = client if client is not None else _get_client()
    try:
        resp = http.head_object(Bucket=_bucket(), Key=object_key)
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get(
            "HTTPStatusCode"
        )
        if code in ("404", "NoSuchKey", "NotFound") or status == 404:
            raise ObjectStorageError(ERR_OBJECT_MISSING, "原图不存在") from exc
        _logger.warning(
            "wrong_notebook.storage_head_failed code=%s", ERR_TEMPORARY
        )
        raise ObjectStorageError(ERR_TEMPORARY, _sanitize_sdk_message(exc)) from exc

    content_type = str(resp.get("ContentType") or "").split(";")[0].strip().lower()
    length = int(resp.get("ContentLength") or 0)
    etag = str(resp.get("ETag") or "").strip().strip('"')
    return ObjectHeadResult(
        content_type=content_type,
        content_length=length,
        etag=etag,
    )


def read_object_prefix(
    object_key: str,
    *,
    max_bytes: int = MAGIC_BYTES,
    client: Any = None,
) -> bytes:
    """Range-GET at most ``max_bytes`` (default 32) from the object start."""
    http = client if client is not None else _get_client()
    n = max(1, min(int(max_bytes), MAGIC_BYTES))
    body = None
    try:
        resp = http.get_object(
            Bucket=_bucket(),
            Key=object_key,
            Range="bytes=0-{0}".format(n - 1),
        )
        body = resp["Body"]
        data = body.read(n)
        return data[:n]
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get(
            "HTTPStatusCode"
        )
        if code in ("404", "NoSuchKey", "NotFound") or status == 404:
            raise ObjectStorageError(ERR_OBJECT_MISSING, "原图不存在") from exc
        _logger.warning(
            "wrong_notebook.storage_range_failed code=%s", ERR_TEMPORARY
        )
        raise ObjectStorageError(ERR_TEMPORARY, _sanitize_sdk_message(exc)) from exc
    finally:
        if body is not None:
            try:
                body.close()
            except Exception:  # noqa: BLE001
                pass


def confirm_webp_object(
    object_key: str,
    *,
    expected_bytes: int,
    client: Any = None,
) -> ObjectHeadResult:
    """HEAD + 32-byte magic check. Raises ``ObjectStorageError`` on failure."""
    head = head_object(object_key, client=client)
    if head.content_type != WEBP_CONTENT_TYPE:
        raise ObjectStorageError(
            ERR_INVALID_CONTENT_TYPE, "对象类型必须为 image/webp"
        )
    if head.content_length <= 0 or head.content_length > MAX_IMAGE_BYTES:
        raise ObjectStorageError(ERR_SIZE_INVALID, "对象大小不合法")
    if expected_bytes > 0 and head.content_length != int(expected_bytes):
        raise ObjectStorageError(ERR_SIZE_INVALID, "对象大小与声明不符")

    header = read_object_prefix(object_key, max_bytes=MAGIC_BYTES, client=client)
    if not is_webp_magic(header):
        raise ObjectStorageError(ERR_INVALID_MAGIC, "不是有效的 WebP 文件")
    return head


def delete_object(
    object_key: str,
    *,
    client: Any = None,
) -> None:
    """Delete object. Missing object is treated as success (idempotent)."""
    http = client if client is not None else _get_client()
    try:
        http.delete_object(Bucket=_bucket(), Key=object_key)
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get(
            "HTTPStatusCode"
        )
        if code in ("404", "NoSuchKey", "NotFound") or status == 404:
            return
        _logger.warning(
            "wrong_notebook.storage_delete_failed code=%s", ERR_TEMPORARY
        )
        raise ObjectStorageError(ERR_TEMPORARY, _sanitize_sdk_message(exc)) from exc
