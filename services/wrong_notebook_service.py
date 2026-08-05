"""Business logic for the wrong-notebook module (no SQL / boto3 / AI in routes)."""

from __future__ import annotations

import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from db.base import StoreBackend
from models import AppData, WrongNotebookEntry
from services import object_storage_service, student_service
from services.object_storage_service import ObjectStorageError
from services.wrong_notebook_ai_service import render_safe_markdown

_logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_ACTIVE_PER_USER = 10
MAX_MARKDOWN_CHARS = 50_000
MAX_ERROR_CHARS = 500
MAX_FILENAME_CHARS = 255
RETRY_COOLDOWN_SECONDS = 30
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50
MAX_STATUS_IDS = 20
WORKER_HEARTBEAT_KEY = "wrong_notebook.worker_heartbeat"
WORKER_OFFLINE_SECONDS = 120

ACTIVE_AI_STATUSES = frozenset({"waiting_upload", "pending", "processing"})
VALID_AI_FILTERS = frozenset(
    {"waiting_upload", "pending", "processing", "done", "failed", "cancelled"}
)

# User-facing short messages for AI / upload error codes.
ERROR_LABELS = {
    "config_missing": "识别服务未配置，请联系管理员",
    "auth_failed": "识别服务认证失败",
    "model_not_found": "识别模型不可用",
    "rate_limited": "识别繁忙，请稍后重试",
    "provider_5xx": "识别服务暂时不可用",
    "timeout": "识别超时，可重新识别",
    "network_error": "识别网络异常，可重新识别",
    "empty_output": "识别结果为空，可重新识别",
    "output_too_large": "识别结果过长",
    "invalid_output": "识别结果格式异常",
    "image_url_unsupported": "当前模型不支持图片链接",
    "image_missing": "原图暂不可用",
    "worker_lost": "识别任务中断，可重新识别",
    "storage_not_configured": "对象存储未配置",
    "object_missing": "原图不存在或已清理",
    "invalid_content_type": "图片类型无效",
    "size_invalid": "图片大小不合法",
    "invalid_magic": "图片格式无效",
    "storage_temporary_error": "对象存储暂时不可用",
}


class WrongNotebookError(Exception):
    """Service-layer error with HTTP-ish ``status`` and stable ``code``."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
    ) -> None:
        self.code = code
        self.message = (message or "")[:MAX_ERROR_CHARS]
        self.status = int(status)
        super().__init__(self.message or code)


def is_enabled() -> bool:
    raw = (os.environ.get("WRONG_NOTEBOOK_ENABLED") or "").strip().lower()
    if not raw:
        return False
    return raw not in ("0", "false", "no", "off")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def clean_original_filename(name: str) -> str:
    """Strip paths/control chars; cap length. Never used in object keys."""
    text = (name or "").replace("\\", "/").split("/")[-1]
    text = re.sub(r"[\x00-\x1f\x7f]", "", text).strip()
    if len(text) > MAX_FILENAME_CHARS:
        text = text[:MAX_FILENAME_CHARS]
    return text or "image.webp"


def new_entry_id() -> str:
    return uuid.uuid4().hex


def build_object_key(entry_id: str, *, now: Optional[datetime] = None) -> str:
    """PII-free key: wrong-notebook/YYYY/MM/<entry_id>.webp"""
    ts = now or _utcnow()
    eid = (entry_id or "").strip() or new_entry_id()
    return "wrong-notebook/{0:04d}/{1:02d}/{2}.webp".format(ts.year, ts.month, eid)


def validate_client_request_id(raw: str) -> str:
    text = (raw or "").strip()
    try:
        return str(uuid.UUID(text))
    except (ValueError, TypeError, AttributeError) as exc:
        raise WrongNotebookError(
            "invalid_client_request_id", "client_request_id 必须是 UUID"
        ) from exc


def short_error_message(entry: WrongNotebookEntry) -> str:
    code = (entry.ai_error_code or "").strip()
    if not code:
        return ""
    label = ERROR_LABELS.get(code)
    if label:
        return label
    msg = (entry.ai_error_message or "").strip()
    return msg[:MAX_ERROR_CHARS] if msg else code


def has_unapplied_ai(entry: WrongNotebookEntry) -> bool:
    if entry.markdown_source != "user":
        return False
    ai = entry.ai_markdown or ""
    return bool(ai) and ai != (entry.markdown or "")


def user_can_access_student(
    scope_ids: Optional[Set[str]],
    stu_id: str,
) -> bool:
    if scope_ids is None:
        return True
    return stu_id in scope_ids


def parse_page(raw: Any, default: int = 1) -> int:
    try:
        page = int(raw)
    except (TypeError, ValueError):
        page = default
    return max(1, page)


def parse_page_size(raw: Any, default: int = DEFAULT_PAGE_SIZE) -> int:
    try:
        size = int(raw)
    except (TypeError, ValueError):
        size = default
    return max(1, min(size, MAX_PAGE_SIZE))


def count_active_for_user(backend: StoreBackend, created_by: str) -> int:
    """Count waiting/pending/processing rows created by this user."""
    uid = (created_by or "").strip()
    if not uid:
        return 0
    try:
        return int(
            backend.count_wrong_notebook_entries(created_by=uid, active_only=True)
        )
    except Exception:  # noqa: BLE001
        # Fallback for older backends without count helper.
        count = 0
        offset = 0
        while True:
            rows = backend.list_wrong_notebook_entries(
                limit=50, offset=offset, light=True
            )
            if not rows:
                break
            for entry in rows:
                if entry.created_by == uid and entry.ai_status in ACTIVE_AI_STATUSES:
                    count += 1
            if len(rows) < 50:
                break
            offset += 50
        return count


def ensure_student_exists(data: AppData, stu_id: str) -> None:
    stu = student_service.find_student_by_id(data, stu_id)
    if stu is None:
        raise WrongNotebookError("student_not_found", "学生不存在", status=404)


def issue_upload(
    backend: StoreBackend,
    data: AppData,
    *,
    stu_id: str,
    created_by: str,
    client_request_id: str,
    original_filename: str,
    image_bytes: int,
    image_width: int = 0,
    image_height: int = 0,
    scope_ids: Optional[Set[str]] = None,
    storage_client: Any = None,
) -> Dict[str, Any]:
    """Create issued row (or reuse idempotent key) and return PUT presign payload."""
    if not object_storage_service.is_configured() and storage_client is None:
        raise WrongNotebookError(
            "storage_unavailable",
            "对象存储暂时不可用",
            status=503,
        )

    sid = (stu_id or "").strip()
    if not sid:
        raise WrongNotebookError("invalid_stu_id", "请选择学生")
    if not user_can_access_student(scope_ids, sid):
        raise WrongNotebookError("forbidden", "无权访问该学生", status=404)

    ensure_student_exists(data, sid)
    req_id = validate_client_request_id(client_request_id)
    filename = clean_original_filename(original_filename)

    try:
        nbytes = int(image_bytes)
    except (TypeError, ValueError) as exc:
        raise WrongNotebookError("invalid_size", "图片大小无效") from exc
    if nbytes <= 0:
        raise WrongNotebookError("invalid_size", "图片大小无效")
    if nbytes > MAX_IMAGE_BYTES:
        raise WrongNotebookError(
            "too_large",
            "压缩后图片不能超过 5 MiB",
            status=413,
        )

    try:
        width = max(0, int(image_width or 0))
        height = max(0, int(image_height or 0))
    except (TypeError, ValueError) as exc:
        raise WrongNotebookError("invalid_dimensions", "图片尺寸无效") from exc

    # Store create is unique on (created_by, client_request_id).
    entry_id = new_entry_id()
    object_key = build_object_key(entry_id)

    active = count_active_for_user(backend, created_by)
    try:
        entry = backend.create_wrong_notebook_upload(
            entry_id=entry_id,
            stu_id=sid,
            created_by=created_by,
            client_request_id=req_id,
            object_key=object_key,
            original_filename=filename,
            image_bytes=nbytes,
            image_width=width,
            image_height=height,
        )
    except Exception as exc:  # noqa: BLE001
        _logger.warning("wrong_notebook.upload_issue_db_failed")
        raise WrongNotebookError(
            "db_unavailable", "数据库暂时不可用", status=503
        ) from exc

    # Idempotent reuse may return an older row; only enforce quota on new inserts.
    is_new = entry.id == entry_id
    if is_new and active >= MAX_ACTIVE_PER_USER:
        backend.soft_delete_wrong_notebook_entry(entry.id)
        raise WrongNotebookError(
            "active_limit",
            "进行中的错题过多，请等待识别完成后再上传",
            status=429,
        )

    # If create returned an existing row (idempotent), use its key.
    try:
        put = object_storage_service.generate_presigned_put(
            entry.object_key, client=storage_client
        )
    except ObjectStorageError as exc:
        status = 503 if exc.code in (
            object_storage_service.ERR_NOT_CONFIGURED,
            object_storage_service.ERR_TEMPORARY,
            object_storage_service.ERR_SIGN,
        ) else 400
        raise WrongNotebookError(exc.code, exc.message or "对象存储不可用", status=status) from exc

    _logger.info(
        "wrong_notebook.upload_issued entry_id=%s generation=%s",
        entry.id,
        entry.ai_generation,
    )
    return {
        "entry_id": entry.id,
        "upload_url": put.upload_url,
        "headers": dict(put.headers),
        "expires_at": put.expires_at.isoformat().replace("+00:00", "Z"),
    }


def confirm_upload(
    backend: StoreBackend,
    entry_id: str,
    *,
    scope_ids: Optional[Set[str]] = None,
    storage_client: Any = None,
    etag_hint: str = "",
) -> Dict[str, Any]:
    """HEAD + magic confirm; transition issued → ready/pending (idempotent)."""
    entry = backend.get_wrong_notebook_entry(entry_id)
    if entry is None or entry.deleted_at is not None:
        raise WrongNotebookError("not_found", "记录不存在", status=404)
    if not user_can_access_student(scope_ids, entry.stu_id):
        raise WrongNotebookError("not_found", "记录不存在", status=404)

    # Already confirmed — any ready upload is idempotent (AI may have progressed).
    if entry.upload_status == "ready" and entry.deleted_at is None:
        return {"entry_id": entry.id, "ai_status": entry.ai_status}

    if entry.upload_status != "issued" or entry.ai_status != "waiting_upload":
        raise WrongNotebookError(
            "invalid_state", "当前状态不可确认上传", status=409
        )
    if entry.cleanup_lease_token:
        raise WrongNotebookError(
            "invalid_state", "上传记录已进入清理，无法确认", status=409
        )

    try:
        head = object_storage_service.confirm_webp_object(
            entry.object_key,
            expected_bytes=entry.image_bytes,
            client=storage_client,
        )
    except ObjectStorageError as exc:
        transient = exc.code in (
            object_storage_service.ERR_TEMPORARY,
            object_storage_service.ERR_NOT_CONFIGURED,
            object_storage_service.ERR_SIGN,
        )
        if transient:
            # Keep issued row so the client can retry confirm with same entry.
            raise WrongNotebookError(
                exc.code, "对象存储暂时不可用", status=503
            ) from exc
        # Deterministic invalid object → soft-delete for cleanup.
        backend.confirm_wrong_notebook_upload(entry.id, success=False)
        raise WrongNotebookError(exc.code, exc.message or "上传校验失败", status=400) from exc

    etag = (etag_hint or "").strip().strip('"') or head.etag
    updated = backend.confirm_wrong_notebook_upload(
        entry.id,
        success=True,
        object_etag=etag,
        image_bytes=head.content_length,
    )
    if updated is None:
        raise WrongNotebookError("invalid_state", "确认上传失败", status=409)

    _logger.info(
        "wrong_notebook.upload_confirmed entry_id=%s status=%s",
        updated.id,
        updated.ai_status,
    )
    return {"entry_id": updated.id, "ai_status": updated.ai_status}


def list_entries(
    backend: StoreBackend,
    *,
    scope_ids: Optional[Set[str]] = None,
    student_id: str = "",
    ai_status: str = "",
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> Tuple[List[WrongNotebookEntry], List[str], int]:
    """Return page of entries, active IDs for polling, and total matching count."""
    status_filter = (ai_status or "").strip()
    if status_filter and status_filter not in VALID_AI_FILTERS:
        raise WrongNotebookError("invalid_status", "状态筛选无效")

    stu = (student_id or "").strip()
    if stu:
        if not user_can_access_student(scope_ids, stu):
            raise WrongNotebookError("not_found", "学生不存在", status=404)
        stu_ids: Optional[Sequence[str]] = [stu]
    elif scope_ids is not None:
        stu_ids = list(scope_ids)
    else:
        stu_ids = None

    size = parse_page_size(page_size)
    page_n = parse_page(page)
    offset = (page_n - 1) * size
    total = backend.count_wrong_notebook_entries(
        stu_ids=stu_ids,
        ai_status=status_filter or None,
    )
    rows = backend.list_wrong_notebook_entries(
        stu_ids=stu_ids,
        ai_status=status_filter or None,
        limit=size,
        offset=offset,
        light=True,
    )
    # Active IDs for SSR poll bootstrap (same student/status scope, up to 20).
    active_rows = backend.list_wrong_notebook_entries(
        stu_ids=stu_ids,
        limit=50,
        offset=0,
        light=True,
    )
    active_ids = [
        e.id
        for e in active_rows
        if e.ai_status in ("pending", "processing", "waiting_upload")
    ][:20]
    return rows, active_ids, total


def get_entry_for_user(
    backend: StoreBackend,
    entry_id: str,
    *,
    scope_ids: Optional[Set[str]] = None,
) -> WrongNotebookEntry:
    entry = backend.get_wrong_notebook_entry(entry_id)
    if entry is None or entry.deleted_at is not None:
        raise WrongNotebookError("not_found", "记录不存在", status=404)
    if not user_can_access_student(scope_ids, entry.stu_id):
        raise WrongNotebookError("not_found", "记录不存在", status=404)
    return entry


def status_payloads(
    backend: StoreBackend,
    entry_ids: Sequence[str],
    *,
    scope_ids: Optional[Set[str]] = None,
    detail_url_builder,
) -> List[Dict[str, Any]]:
    ids = [i.strip() for i in entry_ids if (i or "").strip()]
    if len(ids) > MAX_STATUS_IDS:
        raise WrongNotebookError(
            "too_many_ids", "一次最多查询 20 条状态", status=400
        )
    if not ids:
        return []

    rows = backend.get_wrong_notebook_statuses(ids)
    by_id = {e.id: e for e in rows}
    out: List[Dict[str, Any]] = []
    for eid in ids:
        entry = by_id.get(eid)
        if entry is None or entry.deleted_at is not None:
            continue
        if not user_can_access_student(scope_ids, entry.stu_id):
            continue
        updated = entry.updated_at.isoformat().replace("+00:00", "Z") if entry.updated_at else ""
        out.append(
            {
                "id": entry.id,
                "stu_id": entry.stu_id,
                "upload_status": entry.upload_status,
                "ai_status": entry.ai_status,
                "markdown_source": entry.markdown_source,
                "error": short_error_message(entry),
                "ai_error_message": short_error_message(entry),
                "updated_at": updated,
                "detail_url": detail_url_builder(entry.id),
                "has_unapplied_ai": has_unapplied_ai(entry),
            }
        )
    return out


def image_redirect_url(
    backend: StoreBackend,
    entry_id: str,
    *,
    scope_ids: Optional[Set[str]] = None,
    storage_client: Any = None,
) -> str:
    entry = get_entry_for_user(backend, entry_id, scope_ids=scope_ids)
    if entry.upload_status != "ready":
        raise WrongNotebookError("image_unavailable", "原图暂不可用", status=404)
    try:
        return object_storage_service.generate_presigned_get(
            entry.object_key,
            expires_in=object_storage_service.GET_VIEW_TTL_SECONDS,
            client=storage_client,
        )
    except ObjectStorageError as exc:
        raise WrongNotebookError(
            "image_unavailable", "原图暂不可用", status=404
        ) from exc


def edit_markdown(
    backend: StoreBackend,
    entry_id: str,
    *,
    markdown: str,
    version: int,
    scope_ids: Optional[Set[str]] = None,
) -> WrongNotebookEntry:
    entry = get_entry_for_user(backend, entry_id, scope_ids=scope_ids)
    text = markdown if markdown is not None else ""
    if len(text) > MAX_MARKDOWN_CHARS:
        raise WrongNotebookError("markdown_too_long", "内容不能超过 50000 字符")
    try:
        ver = int(version)
    except (TypeError, ValueError) as exc:
        raise WrongNotebookError("invalid_version", "版本号无效") from exc

    updated = backend.update_wrong_notebook_markdown(
        entry.id, markdown=text, version=ver
    )
    if updated is None:
        # Version conflict or race.
        latest = backend.get_wrong_notebook_entry(entry_id)
        raise WrongNotebookError(
            "version_conflict",
            "内容已被更新，请刷新后重试",
            status=409,
        )
    _logger.info(
        "wrong_notebook.entry_edited entry_id=%s version=%s",
        updated.id,
        updated.version,
    )
    return updated


def retry_ai(
    backend: StoreBackend,
    entry_id: str,
    *,
    scope_ids: Optional[Set[str]] = None,
) -> WrongNotebookEntry:
    entry = get_entry_for_user(backend, entry_id, scope_ids=scope_ids)
    if entry.upload_status != "ready" or entry.ai_status not in ("failed", "done"):
        raise WrongNotebookError("invalid_state", "当前状态不可重新识别", status=409)

    ref = entry.ai_completed_at or entry.updated_at
    if ref is not None:
        age = (_utcnow() - ref).total_seconds()
        if age < RETRY_COOLDOWN_SECONDS:
            raise WrongNotebookError(
                "retry_cooldown",
                "请稍后再重新识别",
                status=429,
            )

    updated = backend.retry_wrong_notebook_ai(entry.id)
    if updated is None:
        raise WrongNotebookError("invalid_state", "重新识别失败", status=409)
    _logger.info(
        "wrong_notebook.job_retry entry_id=%s generation=%s",
        updated.id,
        updated.ai_generation,
    )
    return updated


def apply_ai(
    backend: StoreBackend,
    entry_id: str,
    *,
    version: int,
    scope_ids: Optional[Set[str]] = None,
) -> WrongNotebookEntry:
    entry = get_entry_for_user(backend, entry_id, scope_ids=scope_ids)
    if not entry.ai_markdown:
        raise WrongNotebookError("no_ai_draft", "没有可采用的 AI 稿", status=400)
    try:
        ver = int(version)
    except (TypeError, ValueError) as exc:
        raise WrongNotebookError("invalid_version", "版本号无效") from exc

    updated = backend.apply_wrong_notebook_ai(entry.id, version=ver)
    if updated is None:
        raise WrongNotebookError(
            "version_conflict",
            "内容已被更新，请刷新后重试",
            status=409,
        )
    return updated


def soft_delete(
    backend: StoreBackend,
    entry_id: str,
    *,
    scope_ids: Optional[Set[str]] = None,
) -> WrongNotebookEntry:
    entry = get_entry_for_user(backend, entry_id, scope_ids=scope_ids)
    updated = backend.soft_delete_wrong_notebook_entry(entry.id)
    if updated is None:
        raise WrongNotebookError("not_found", "记录不存在", status=404)
    _logger.info(
        "wrong_notebook.entry_deleted entry_id=%s generation=%s",
        updated.id,
        updated.ai_generation,
    )
    return updated


def entry_view_model(
    entry: WrongNotebookEntry,
    *,
    student_name: str = "",
    worker_online: Optional[bool] = None,
) -> Dict[str, Any]:
    """Template-friendly dict (no lease tokens / signed URLs)."""
    return {
        "id": entry.id,
        "stu_id": entry.stu_id,
        "student_name": student_name,
        "original_filename": entry.original_filename,
        "upload_status": entry.upload_status,
        "ai_status": entry.ai_status,
        "markdown": entry.markdown,
        "ai_markdown": entry.ai_markdown,
        "markdown_html": render_safe_markdown(entry.markdown),
        "ai_markdown_html": render_safe_markdown(entry.ai_markdown)
        if has_unapplied_ai(entry)
        else "",
        "markdown_source": entry.markdown_source,
        "has_unapplied_ai": has_unapplied_ai(entry),
        "version": entry.version,
        "ai_model": entry.ai_model,
        "prompt_version": entry.prompt_version,
        "error": short_error_message(entry),
        "ai_error_code": entry.ai_error_code,
        "image_width": entry.image_width,
        "image_height": entry.image_height,
        "image_bytes": entry.image_bytes,
        "created_at": entry.created_at,
        "updated_at": entry.updated_at,
        "ai_completed_at": entry.ai_completed_at,
        "worker_offline_hint": bool(
            worker_online is False
            and entry.ai_status in ("pending", "processing")
        ),
    }


def worker_heartbeat_fresh(backend: StoreBackend) -> bool:
    raw = ""
    try:
        raw = (backend.get_setting(WORKER_HEARTBEAT_KEY) or "").strip()
    except Exception:  # noqa: BLE001
        return False
    if not raw:
        return False
    try:
        # Accept ISO timestamps.
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (_utcnow() - ts).total_seconds() <= WORKER_OFFLINE_SECONDS
    except ValueError:
        return False


def mark_student_notebook_deleted(backend: StoreBackend, stu_id: str) -> int:
    """Soft-delete all active notebook rows for a removed student."""
    sid = (stu_id or "").strip()
    if not sid:
        return 0
    return backend.mark_orphaned_wrong_notebook_entries(stu_ids=[sid])


def reconcile_orphans(backend: StoreBackend) -> int:
    return backend.mark_orphaned_wrong_notebook_entries()
