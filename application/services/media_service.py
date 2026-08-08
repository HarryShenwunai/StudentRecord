"""Application boundary for private media metadata and controlled bytes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
import uuid

from application.errors import ForbiddenError, NotFoundError, ValidationError
from application.ports.media import ObjectStorage, ObjectStorageError
from models import HomeWorkRecord
from utils import generate_id


_STORAGE_FACTORY: Callable[[str | None], ObjectStorage] | None = None


def configure_storage_factory(factory: Callable[[str | None], ObjectStorage]) -> None:
    """Inject the concrete storage factory from the composition root."""

    global _STORAGE_FACTORY
    _STORAGE_FACTORY = factory


def _storage_for(choice: str | None = None) -> ObjectStorage:
    if _STORAGE_FACTORY is None:
        raise ObjectStorageError("storage_unavailable", "private media storage is not configured")
    return _STORAGE_FACTORY(choice)


def _factory(target):
    return getattr(target, "uow_factory", target)


class ClassicDataQueryService:
    """Read the compatibility AppData projection through a repository."""

    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def load(self):
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            value = uow.repositories.classic.load_app_data()
            uow.rollback()
            return value


class PrivateMediaCommandService:
    def __init__(self, target, *, storage: ObjectStorage | None = None) -> None:
        self.uow_factory = _factory(target)
        self.storage = storage or _storage_for()

    def store_image(self, *, owner_id: str, scope: str, scope_id: str | None,
                    data: bytes, mime_type: str, retention_days: int | None = 30,
                    status: str = "ACTIVE") -> dict[str, Any]:
        if not owner_id or not scope:
            raise ValidationError("media owner and scope are required")
        stored = self.storage.put_bytes(data, mime_type=mime_type, retention_days=retention_days)
        try:
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                row = uow.repositories.media.add({
                    "owner_id": owner_id, "scope": scope, "scope_id": scope_id,
                    "backend": self.storage.backend, "path": stored.path,
                    "object_key": stored.object_key, "mime_type": stored.mime_type,
                    "size_bytes": stored.size_bytes, "sha256": stored.sha256,
                    "retention_until": stored.retention_until.isoformat() if stored.retention_until else None,
                    "status": status,
                })
                uow.commit()
                return row
        except Exception:
            # Storage bytes are written before the transaction.  Compensate a
            # failed metadata transaction so orphaned private objects cannot
            # accumulate.
            try:
                self.storage.delete(stored.object_key)
            except Exception:
                pass
            raise

    def soft_delete(self, media_id: str, *, owner_id: str, is_admin: bool = False) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.media.get(media_id)
            if row is None or (not is_admin and row.get("owner_id") != owner_id):
                raise NotFoundError("media object not found")
            result = uow.repositories.media.soft_delete(media_id)
            uow.commit()
        if result:
            try:
                storage = self.storage
                if getattr(storage, "backend", "") != row.get("backend"):
                    storage = _storage_for("local" if row.get("backend") == "local" else "external")
                storage.delete(row["object_key"])
            except Exception:
                # Metadata remains DELETED; cleanup can retry storage deletion.
                pass
        return result or row

    def mark_active(self, media_id: str, *, owner_id: str, is_admin: bool = False) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.media.get(media_id)
            if row is None or (not is_admin and row.get("owner_id") != owner_id):
                raise NotFoundError("media object not found")
            result = uow.repositories.media.mark_active(media_id)
            uow.commit()
            return result or row


class PrivateMediaQueryService:
    def __init__(self, target, *, storage: ObjectStorage | None = None) -> None:
        self.uow_factory = _factory(target)
        self.storage = storage

    def metadata(self, media_id: str, *, include_deleted: bool = False) -> dict[str, Any] | None:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.media.get(media_id, include_deleted=include_deleted)
            if row is not None and not include_deleted and self._expired(row):
                # Reads must be side-effect free.  Retention expiry is handled
                # by ``MediaRetentionCleanupCommandService`` explicitly.
                uow.rollback()
                return None
            uow.rollback()
            return row

    def get(self, media_id: str, *, owner_id: str, is_admin: bool = False) -> tuple[dict[str, Any], bytes]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.media.get(media_id)
            uow.rollback()
        if row is None or (not is_admin and row.get("owner_id") != owner_id):
            raise NotFoundError("media object not found")
        if self._expired(row):
            raise NotFoundError("private media retention has expired")
        storage = self._storage(row)
        return row, storage.read_bytes(row["object_key"], max_bytes=int(row.get("size_bytes") or 0) + 1)

    def _storage(self, row: dict[str, Any]) -> ObjectStorage:
        if self.storage is not None:
            return self.storage
        return _storage_for("local" if row.get("backend") == "local" else "external")

    def _delete_bytes(self, row: dict[str, Any]) -> None:
        try:
            self._storage(row).delete(row["object_key"])
        except Exception:
            pass

    @staticmethod
    def _expired(row: dict[str, Any]) -> bool:
        value = row.get("retention_until")
        if not value:
            return False
        try:
            stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return stamp <= datetime.now(timezone.utc)
        except (TypeError, ValueError):
            return False


class MediaRetentionCleanupCommandService:
    """Explicitly expire private media and remove its backing object.

    ``PrivateMediaQueryService`` deliberately never mutates rows.  A worker,
    scheduled command, or administrator invokes this service to perform the
    destructive retention operation in a bounded batch.
    """

    def __init__(self, target, *, storage: ObjectStorage | None = None) -> None:
        self.uow_factory = _factory(target)
        self.storage = storage

    def cleanup_expired(self, *, limit: int = 100) -> int:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.media.list_expired(limit=limit)
            changed: list[dict[str, Any]] = []
            for row in rows:
                result = uow.repositories.media.soft_delete(row["id"])
                if result is not None:
                    changed.append(row)
            uow.commit()
        for row in changed:
            try:
                self._storage(row).delete(row["object_key"])
            except Exception:
                # Metadata remains DELETED; a later operational cleanup can
                # retry object deletion without making the row readable.
                continue
        return len(changed)

    def _storage(self, row: dict[str, Any]) -> ObjectStorage:
        if self.storage is not None:
            return self.storage
        return _storage_for("local" if row.get("backend") == "local" else "external")


class ManualNotebookCommandService:
    """Persist a teacher-reviewed local wrong-notebook image and Markdown.

    The HTTP adapter does not coordinate the legacy row state machine; this
    application command owns the compatibility calls and the media metadata.
    """

    def __init__(self, target, *, storage: ObjectStorage | None = None) -> None:
        self.target = target
        self.storage = storage or _storage_for("local")

    def create(self, *, owner_id: str, student_id: str, data: bytes,
               mime_type: str, filename: str, markdown: str = "") -> dict[str, Any]:
        return ManualMediaReviewCommandService(self.target, storage=self.storage).create_notebook_draft(
            owner_id=owner_id, student_id=student_id, data=data,
            mime_type=mime_type, filename=filename, markdown=markdown,
        )


class ManualMediaReviewCommandService:
    """Two-step local review command: draft first, publish on confirmation."""

    def __init__(self, target, *, storage: ObjectStorage | None = None, storage_choice: str | None = None) -> None:
        self.target = target
        self.uow_factory = _factory(target)
        self.storage = storage or _storage_for(storage_choice or "local")

    def _draft(self, *, owner_id: str, student_id: str, data: bytes, mime_type: str,
               kind: str, markdown: str = "", filename: str = "", **fields: Any) -> dict[str, Any]:
        if kind not in {"PHOTO_GRADE", "WRONG_NOTEBOOK"}:
            raise ValidationError("unsupported manual review kind")
        stored = self.storage.put_bytes(data, mime_type=mime_type, retention_days=30)
        try:
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                media = uow.repositories.media.add({
                    "owner_id": owner_id, "scope": "student", "scope_id": student_id,
                    "backend": self.storage.backend, "path": stored.path,
                    "object_key": stored.object_key, "mime_type": stored.mime_type,
                    "size_bytes": stored.size_bytes, "sha256": stored.sha256,
                    "retention_until": stored.retention_until.isoformat() if stored.retention_until else None,
                    "status": "PENDING_REVIEW",
                })
                review = uow.repositories.manual_reviews.create({
                    "media_id": media["id"], "owner_id": owner_id, "student_id": student_id,
                    "kind": kind, "markdown": markdown or None, **fields,
                })
                uow.repositories.audit.record(
                    actor_id=owner_id, action="MANUAL_MEDIA_DRAFT_CREATED",
                    entity_type="manual_media_review", entity_id=review["id"], after=review,
                )
                uow.commit()
                return review
        except Exception:
            try:
                self.storage.delete(stored.object_key)
            except Exception:
                pass
            raise

    def create_photo_draft(self, *, owner_id: str, student_id: str, data: bytes,
                           mime_type: str, date: str, module_name: str,
                           content: str = "", correct: int | None = None,
                           wrong: int | None = None, total: int | None = None,
                           notes: str = "") -> dict[str, Any]:
        return self._draft(
            owner_id=owner_id, student_id=student_id, data=data, mime_type=mime_type,
            kind="PHOTO_GRADE", date=date, module_name=module_name, content=content,
            correct=correct, wrong=wrong, total=total, notes=notes,
        )

    def create_notebook_draft(self, *, owner_id: str, student_id: str, data: bytes,
                              mime_type: str, filename: str, markdown: str = "") -> dict[str, Any]:
        return self._draft(
            owner_id=owner_id, student_id=student_id, data=data, mime_type=mime_type,
            kind="WRONG_NOTEBOOK", markdown=markdown, content=filename,
        )

    def update_draft(self, review_id: str, *, actor_id: str, is_admin: bool = False, **changes: Any) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            draft = uow.repositories.manual_reviews.get(review_id)
            if draft is None:
                raise NotFoundError("manual review draft not found")
            self._authorize(draft, actor_id, is_admin)
            row = uow.repositories.manual_reviews.update_draft(
                review_id, actor_id=actor_id, is_admin=is_admin, **changes,
            )
            if row is None:
                raise NotFoundError("manual review draft not found or already reviewed")
            uow.commit()
            return row

    def _authorize(self, draft: dict[str, Any], actor_id: str, is_admin: bool) -> None:
        if not is_admin and draft.get("owner_id") != actor_id:
            raise ForbiddenError("manual review is outside your scope")

    def apply_ai_suggestion(self, review_id: str, *, actor_id: str,
                            is_admin: bool = False) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            draft = uow.repositories.manual_reviews.get(review_id)
            if draft is None:
                raise NotFoundError("manual review draft not found")
            self._authorize(draft, actor_id, is_admin)
            result = uow.repositories.manual_reviews.apply_ai_suggestion(
                review_id, actor_id=actor_id, is_admin=is_admin,
            )
            if result is None:
                raise ValidationError("no pending AI suggestion is available")
            uow.repositories.audit.record(
                actor_id=actor_id, action="MANUAL_MEDIA_AI_APPLIED",
                entity_type="manual_media_review", entity_id=review_id,
                before=draft, after=result,
            )
            uow.commit()
            return result

    def reject(self, review_id: str, *, reviewer_id: str, reason: str = "", is_admin: bool = False) -> dict[str, Any]:
        object_key = None
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            draft = uow.repositories.manual_reviews.get(review_id)
            if draft is None:
                raise NotFoundError("manual review draft not found")
            self._authorize(draft, reviewer_id, is_admin)
            media = uow.repositories.media.get(draft["media_id"], include_deleted=True)
            object_key = media.get("object_key") if media else None
            result = uow.repositories.manual_reviews.review(
                review_id, status="REJECTED", reviewer_id=reviewer_id, rejection_reason=reason,
            )
            uow.repositories.media.soft_delete(draft["media_id"])
            uow.repositories.audit.record(
                actor_id=reviewer_id, action="MANUAL_MEDIA_REJECTED",
                entity_type="manual_media_review", entity_id=review_id, before=draft, after=result,
            )
            uow.commit()
        if object_key:
            try:
                self.storage.delete(object_key)
            except Exception:
                pass
        return result or draft

    def confirm(self, review_id: str, *, reviewer_id: str, is_admin: bool = False) -> dict[str, Any]:
        """Publish normalized homework/notebook facts and review atomically."""
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            draft = uow.repositories.manual_reviews.get(review_id)
            if draft is None or draft.get("status") != "PENDING_REVIEW":
                raise NotFoundError("manual review draft not found or already reviewed")
            self._authorize(draft, reviewer_id, is_admin)
            media = uow.repositories.media.get(draft["media_id"])
            if media is None or media.get("status") != "PENDING_REVIEW":
                raise ValidationError("manual media is not pending review")
            applied_homework_id = None
            notebook_id = None
            if draft["kind"] == "PHOTO_GRADE":
                if not (draft.get("date") or "").strip() or not (draft.get("module_name") or "").strip():
                    raise ValidationError("manual grade date and module are required")
                correct = int(draft.get("correct") or 0)
                wrong = int(draft.get("wrong") or 0)
                total = int(draft.get("total") or (correct + wrong))
                if total <= 0 or correct < 0 or wrong < 0 or correct + wrong > total:
                    raise ValidationError("manual grade bounds are invalid")
                applied_homework_id = generate_id("HW")
                row = HomeWorkRecord(
                    id=applied_homework_id, stu_id=draft["student_id"], date=draft.get("date") or "",
                    content=draft.get("content") or "", accuracy=float(correct / total),
                    performance=draft.get("notes") or "", module_name=draft.get("module_name") or "",
                )
                uow.repositories.classic.upsert_homework(row)
            else:
                notebook_id = f"WN-M-{uuid.uuid4().hex}"
                entry = uow.repositories.wrong_notebook.create_upload(
                    entry_id=notebook_id, stu_id=draft["student_id"], created_by=draft["owner_id"],
                    client_request_id=f"manual-review-{review_id}", object_key=media["object_key"],
                    original_filename=draft.get("content") or "image", image_bytes=media["size_bytes"],
                    image_mime=media.get("mime_type") or "image/webp",
                )
                uow.repositories.wrong_notebook.confirm_upload(
                    notebook_id, success=True, object_etag=media["sha256"], image_bytes=media["size_bytes"],
                )
                markdown = draft.get("markdown") or ""
                if markdown:
                    uow.repositories.wrong_notebook.update_markdown(
                        notebook_id, markdown=markdown, version=entry.version,
                    )
            result = uow.repositories.manual_reviews.review(
                review_id, status="CONFIRMED", reviewer_id=reviewer_id,
                applied_homework_id=applied_homework_id, wrong_notebook_entry_id=notebook_id,
            )
            uow.repositories.media.mark_active(draft["media_id"])
            uow.repositories.audit.record(
                actor_id=reviewer_id, action="MANUAL_MEDIA_CONFIRMED",
                entity_type="manual_media_review", entity_id=review_id, before=draft, after=result,
            )
            uow.commit()
            return {**(result or draft), "applied_homework_id": applied_homework_id, "wrong_notebook_entry_id": notebook_id}

    def list_drafts(self, *, student_id: str | None = None, owner_id: str | None = None) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.manual_reviews.list(
                student_id=student_id, owner_id=owner_id, statuses=("PENDING_REVIEW",),
            )
            uow.rollback()
            return rows

    def get_draft(self, review_id: str, *, actor_id: str | None = None,
                  is_admin: bool = False) -> dict[str, Any] | None:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.manual_reviews.get(review_id)
            uow.rollback()
            if row is not None and actor_id is not None and not is_admin and row.get("owner_id") != actor_id:
                raise ForbiddenError("manual review is outside your scope")
            return row

    def request_ai_suggestion(self, review_id: str, *, actor_id: str, vision_port: Any,
                               is_admin: bool = False) -> dict[str, Any]:
        """Run a bounded, server-side Vision request for a local draft.

        The port receives raw bytes only inside the application boundary.  Its
        response is persisted as ``ai_markdown`` with ``PENDING_REVIEW`` and
        is never copied into the parent projection until a teacher confirms
        the draft explicitly.
        """
        draft = self.get_draft(review_id, actor_id=actor_id, is_admin=is_admin)
        if draft is None or draft.get("status") != "PENDING_REVIEW":
            raise NotFoundError("manual review draft not found")
        row, data = PrivateMediaQueryService(self.target, storage=self.storage).get(
            draft["media_id"], owner_id=draft["owner_id"], is_admin=is_admin,
        )
        if len(data) > 50 * 1024 * 1024:
            raise ValidationError("private image exceeds the Vision size limit")
        method = getattr(vision_port, "transcribe_from_image_bytes", None)
        if method is None:
            method = getattr(vision_port, "suggest_markdown", None)
        if method is None and callable(vision_port):
            method = vision_port
        if method is None:
            raise ValidationError("vision port does not support image bytes")
        mime_type = row.get("mime_type") or "application/octet-stream"
        try:
            suggestion = method(data, mime_type=mime_type)
        except TypeError:
            # Integrations exposing a positional ``(bytes, mime)`` port remain
            # compatible without ever moving the bytes outside this service.
            suggestion = method(data, mime_type)
        if isinstance(suggestion, dict):
            suggestion = suggestion.get("ai_markdown") or suggestion.get("text") or suggestion.get("markdown") or ""
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            result = uow.repositories.manual_reviews.save_ai_draft(
                review_id, ai_markdown=str(suggestion or ""), actor_id=(None if is_admin else actor_id),
            )
            if result is None:
                raise NotFoundError("manual review draft not found or already reviewed")
            uow.repositories.audit.record(
                actor_id=actor_id, action="MANUAL_MEDIA_AI_SUGGESTION_PENDING",
                entity_type="manual_media_review", entity_id=review_id, after=result,
            )
            uow.commit()
            return result


class VisionBytesApplicationService:
    """Stable name for integrations that request a bounded Vision suggestion."""

    def __init__(self, target, *, vision_port: Any) -> None:
        self.service = ManualMediaReviewCommandService(target)
        self.vision_port = vision_port

    def transcribe_from_image_bytes(self, review_id: str, *, actor_id: str,
                                    is_admin: bool = False) -> dict[str, Any]:
        return self.service.request_ai_suggestion(
            review_id, actor_id=actor_id, vision_port=self.vision_port, is_admin=is_admin,
        )
