"""Application orchestration for wrong-notebook worker jobs.

The process adapter in ``services.wrong_notebook_worker`` delegates here.  All
state transitions share the repository/UoW transaction; external object or AI
calls happen outside the short claim transaction and are finalized only while
the lease remains valid.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from application.errors import ValidationError
from application.services.media_service import PrivateMediaQueryService
from application.services.worker_heartbeat_service import WorkerHeartbeatService

_logger = logging.getLogger(__name__)
AI_IMAGE_URL_TTL_SECONDS = 1200


def _factory(target):
    return getattr(target, "uow_factory", target)


class WrongNotebookWorkerApplicationService:
    def __init__(self, target, *, vision_port: Any | None = None,
                 media_storage: Any | None = None,
                 storage_port: Any | None = None,
                 remote_ai_port: Any | None = None) -> None:
        self.target = target
        self.uow_factory = _factory(target)
        self.vision_port = vision_port
        self.media_storage = media_storage
        self.storage_port = storage_port
        self.remote_ai_port = remote_ai_port

    def heartbeat(self, *, instance_id: str = "wrong-notebook-worker", version: str = "", started_at=None) -> dict[str, Any]:
        # Keep the legacy freshness setting as a compatibility projection,
        # while the WorkerHeartbeat row remains authoritative for readiness.
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.worker_heartbeats.touch(
                "wrong_notebook", instance_id, version, started_at=started_at,
            )
            uow.repositories.settings.set("wrong_notebook.worker_heartbeat", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
            result = uow.repositories.worker_heartbeats.as_dict(row)
            uow.commit()
            return result

    def queue_metrics(self) -> dict[str, int]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            pending = uow.repositories.wrong_notebook.count(ai_status="pending")
            processing = uow.repositories.wrong_notebook.count(ai_status="processing")
            rows = uow.repositories.wrong_notebook.list(ai_status="pending", limit=50)
            uow.rollback()
        now = datetime.now(timezone.utc)
        oldest = 0
        for row in rows:
            stamp = row.next_attempt_at or row.created_at
            if stamp is None:
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            oldest = max(oldest, int(max(0, (now - stamp).total_seconds())))
        return {"pending": int(pending), "processing": int(processing), "oldest_pending_s": oldest}

    def recover_leases(self) -> int:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            value = uow.repositories.wrong_notebook.recover_leases()
            uow.commit()
            return int(value or 0)

    def mark_orphaned(self) -> int:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            value = uow.repositories.wrong_notebook.mark_orphaned()
            uow.commit()
            return int(value or 0)

    def claim(self, lease_token: str | None = None):
        token = lease_token or uuid.uuid4().hex
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            entry = uow.repositories.wrong_notebook.claim_job(token)
            uow.commit()
            return entry

    def _finish_failure(self, entry: Any, *, error_code: str, error_message: str,
                        retryable: bool, retry_delay_seconds: int) -> Any:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            result = uow.repositories.wrong_notebook.fail_job(
                entry.id, generation=entry.ai_generation, lease_token=entry.lease_token,
                error_code=error_code, error_message=error_message,
                retryable=retryable, retry_delay_seconds=retry_delay_seconds,
            )
            if result is None:
                uow.rollback()
                return None
            uow.commit()
            return result

    def _finish_success(self, entry: Any, *, markdown: str, model: str, prompt_version: str) -> Any:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            result = uow.repositories.wrong_notebook.complete_job(
                entry.id, generation=entry.ai_generation, lease_token=entry.lease_token,
                ai_markdown=markdown, ai_model=model, prompt_version=prompt_version,
                # A worker may only persist an isolated AI suggestion.  A
                # teacher explicitly applies it before parent visibility.
                apply_markdown=False,
            )
            if result is None:
                uow.rollback()
                return None
            uow.commit()
            return result

    def _student_grade(self, student_id: str) -> str:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.classic.list_students()
            uow.rollback()
        for row in rows:
            if getattr(row, "id", None) == student_id:
                return getattr(row, "grade", "") or ""
        return ""

    def _local_media(self, object_key: str):
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            media = uow.repositories.media.get_by_key(object_key)
            uow.rollback()
        if media is None or media.get("backend") != "local":
            return None
        storage = self.media_storage
        if storage is None:
            raise ValidationError("本地媒体存储端口未配置")
        row, data = PrivateMediaQueryService(self.target, storage=storage).get(
            media["id"], owner_id=media.get("owner_id") or "", is_admin=True,
        )
        return row, data

    def process(self, entry: Any, *, storage_client: Any = None,
                vision_port: Any | None = None, retry_delay_seconds: int = 30) -> Any:
        """Process one already-claimed entry and atomically finalize its lease."""
        started = time.monotonic()
        port = vision_port or self.vision_port
        try:
            local = self._local_media(entry.object_key)
            if local is not None:
                row, data = local
                if port is None:
                    raise ValidationError("Vision 尚未配置，请联系管理员")
                method = getattr(port, "transcribe_from_image_bytes", None)
                if method is None:
                    raise ValidationError("Vision 不支持受限图片字节")
                try:
                    result = method(data, mime_type=row.get("mime_type") or entry.image_mime or "image/png")
                except TypeError:
                    result = method(data, row.get("mime_type") or entry.image_mime or "image/png")
                if isinstance(result, dict):
                    markdown = str(result.get("markdown") or result.get("text") or result.get("ai_markdown") or "")
                    model = str(result.get("model") or "")
                    prompt_version = str(result.get("prompt_version") or "bytes-v1")
                else:
                    markdown, model, prompt_version = str(result or ""), "", "bytes-v1"
            else:
                if self.storage_port is None or self.remote_ai_port is None:
                    raise ValidationError("外部图片或 Vision 端口未配置")
                image_url = self.storage_port.presigned_get(
                    entry.object_key,
                    expires_in=AI_IMAGE_URL_TTL_SECONDS,
                    client=storage_client,
                )
                result = self.remote_ai_port.transcribe_from_image_url(
                    self.target, image_url, school_grade=self._student_grade(entry.stu_id),
                )
                markdown, model, prompt_version = result.markdown, result.model, result.prompt_version
            if not markdown.strip():
                raise ValidationError("Vision 未返回可复核建议")
            return self._finish_success(entry, markdown=markdown, model=model, prompt_version=prompt_version)
        except Exception as exc:  # sanitized before persistence/logging
            retryable = True
            code = getattr(exc, "code", "worker_error")
            message = str(getattr(exc, "message", exc))[:500]
            if isinstance(exc, ValidationError):
                retryable = False
            retryable = retryable and str(code) not in {"image_missing", "object_missing"}
            result = self._finish_failure(
                entry, error_code=str(code), error_message=message,
                retryable=retryable, retry_delay_seconds=retry_delay_seconds,
            )
            _logger.info("wrong_notebook.worker_result entry_id=%s finalized=%s duration_ms=%s", entry.id, bool(result), int((time.monotonic() - started) * 1000))
            return result

    def cleanup_batch(self, *, storage_client: Any = None, batch_size: int = 10,
                      retry_delay_seconds: int = 60) -> int:
        if self.storage_port is None:
            return 0
        done = 0
        for _ in range(max(1, int(batch_size))):
            token = uuid.uuid4().hex
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.claim_cleanup(token)
                if entry is None:
                    uow.rollback()
                    break
                uow.commit()
            ok = True
            try:
                self.storage_port.delete_object(entry.object_key, client=storage_client)
            except Exception:
                ok = False
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                finished = uow.repositories.wrong_notebook.finish_cleanup(
                    entry.id, success=ok, lease_token=token,
                    retry_delay_seconds=retry_delay_seconds,
                )
                uow.commit()
            if ok and finished:
                done += 1
        return done
