"""ORM repository for wrong-notebook metadata and leases."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import WrongNotebookEntry as WrongNotebookRow
from models import WrongNotebookEntry


class WrongNotebookRepository:
    MAX_AI_ATTEMPTS = 3
    ACTIVE_AI_STATUSES = frozenset({"waiting_upload", "pending", "processing"})

    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert(self, entry: WrongNotebookEntry) -> WrongNotebookRow:
        row = self.session.get(WrongNotebookRow, entry.id)
        values = entry.to_dict()
        if row is None:
            row = WrongNotebookRow(id=entry.id, **{key: value for key, value in values.items() if key != "id"})
            self.session.add(row)
        else:
            for key, value in values.items():
                if key != "id":
                    setattr(row, key, value)
        return row

    def get(self, entry_id: str) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        return _to_domain(row) if row is not None else None

    def list(
        self,
        *,
        stu_ids: Iterable[str] | None = None,
        ai_status: str | None = None,
        include_deleted: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> list[WrongNotebookEntry]:
        statement = select(WrongNotebookRow)
        if not include_deleted:
            statement = statement.where(WrongNotebookRow.deleted_at.is_(None))
        if stu_ids is not None:
            ids = list(stu_ids)
            if not ids:
                return []
            statement = statement.where(WrongNotebookRow.stu_id.in_(ids))
        if ai_status:
            statement = statement.where(WrongNotebookRow.ai_status == ai_status)
        rows = list(self.session.scalars(statement.order_by(WrongNotebookRow.created_at.desc(), WrongNotebookRow.id).offset(max(0, offset)).limit(max(1, min(limit, 50)))))
        return [_to_domain(row) for row in rows]

    def count(self, *, stu_ids: Iterable[str] | None = None, ai_status: str | None = None, include_deleted: bool = False, created_by: str | None = None, active_only: bool = False) -> int:
        statement = select(func.count()).select_from(WrongNotebookRow)
        if not include_deleted:
            statement = statement.where(WrongNotebookRow.deleted_at.is_(None))
        if stu_ids is not None:
            ids = list(stu_ids)
            if not ids:
                return 0
            statement = statement.where(WrongNotebookRow.stu_id.in_(ids))
        if ai_status:
            statement = statement.where(WrongNotebookRow.ai_status == ai_status)
        if created_by:
            statement = statement.where(WrongNotebookRow.created_by == created_by)
        if active_only:
            statement = statement.where(WrongNotebookRow.ai_status.in_(self.ACTIVE_AI_STATUSES))
        return int(self.session.scalar(statement) or 0)

    def create_upload(
        self,
        *,
        entry_id: str,
        stu_id: str,
        created_by: str,
        client_request_id: str,
        object_key: str,
        original_filename: str,
        image_bytes: int,
        image_mime: str = "image/webp",
        image_width: int = 0,
        image_height: int = 0,
    ) -> WrongNotebookEntry:
        existing = self.session.scalar(select(WrongNotebookRow).where(
            WrongNotebookRow.created_by == created_by,
            WrongNotebookRow.client_request_id == client_request_id,
        ))
        if existing is not None:
            return _to_domain(existing)
        duplicate = self.session.scalar(select(WrongNotebookRow).where(WrongNotebookRow.object_key == object_key))
        if duplicate is not None:
            raise ValueError("object_key already exists")
        now = _utcnow()
        row = WrongNotebookRow(
            id=entry_id, stu_id=stu_id, created_by=created_by,
            client_request_id=client_request_id, object_key=object_key,
            original_filename=original_filename or "", image_mime=image_mime or "image/webp",
            image_bytes=int(image_bytes), image_width=int(image_width), image_height=int(image_height),
            upload_status="issued", ai_status="waiting_upload", next_attempt_at=now,
            created_at=now, updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return _to_domain(row)

    def confirm_upload(self, entry_id: str, *, success: bool = True, object_etag: str = "", image_bytes: int | None = None) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None:
            return None
        if success and row.upload_status == "ready" and row.deleted_at is None:
            return _to_domain(row)
        now = _utcnow()
        if success:
            if row.upload_status != "issued" or row.ai_status != "waiting_upload" or row.deleted_at is not None or row.cleanup_lease_token:
                return None
            row.upload_status = "ready"
            row.ai_status = "pending"
            row.object_etag = object_etag or ""
            if image_bytes is not None:
                row.image_bytes = int(image_bytes)
            row.next_attempt_at = now
        else:
            if row.deleted_at is not None:
                return _to_domain(row)
            if row.upload_status not in ("issued", "failed"):
                return None
            row.upload_status = "failed"
            row.ai_status = "cancelled"
            row.ai_generation += 1
            row.lease_token = ""
            row.lease_until = None
            row.deleted_at = now
            row.next_cleanup_at = now
        _touch(row, now)
        self.session.flush()
        return _to_domain(row)

    def update_markdown(self, entry_id: str, *, markdown: str, version: int) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None or row.deleted_at is not None or row.version != version:
            return None
        row.markdown = markdown
        row.markdown_source = "user"
        row.version += 1
        _touch(row)
        self.session.flush()
        return _to_domain(row)

    def retry_ai(self, entry_id: str) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None or row.deleted_at is not None or row.upload_status != "ready" or row.ai_status not in ("failed", "done"):
            return None
        row.ai_status = "pending"
        row.ai_generation += 1
        row.ai_attempts = 0
        row.lease_token = ""
        row.lease_until = None
        row.ai_error_code = ""
        row.ai_error_message = ""
        row.next_attempt_at = _utcnow()
        _touch(row)
        self.session.flush()
        return _to_domain(row)

    def apply_ai(self, entry_id: str, *, version: int) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None or row.deleted_at is not None or row.version != version or not row.ai_markdown:
            return None
        row.markdown = row.ai_markdown
        row.markdown_source = "ai"
        row.version += 1
        _touch(row)
        self.session.flush()
        return _to_domain(row)

    def soft_delete(self, entry_id: str) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None or row.deleted_at is not None:
            return None
        now = _utcnow()
        row.deleted_at = now
        row.ai_status = "cancelled"
        row.ai_generation += 1
        row.lease_token = ""
        row.lease_until = None
        row.next_cleanup_at = now
        _touch(row, now)
        self.session.flush()
        return _to_domain(row)

    def claim_job(self, lease_token: str) -> WrongNotebookEntry | None:
        now = _utcnow()
        statement = (
            select(WrongNotebookRow)
            .where(
                WrongNotebookRow.upload_status == "ready",
                WrongNotebookRow.ai_status == "pending",
                WrongNotebookRow.deleted_at.is_(None),
                (WrongNotebookRow.next_attempt_at.is_(None) | (WrongNotebookRow.next_attempt_at <= now)),
            )
            .order_by(WrongNotebookRow.next_attempt_at, WrongNotebookRow.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = self.session.scalar(statement)
        if row is None:
            return None
        row.ai_status = "processing"
        row.ai_attempts += 1
        row.lease_token = lease_token
        row.lease_until = now + timedelta(seconds=90)
        row.ai_started_at = now
        _touch(row, now)
        self.session.flush()
        return _to_domain(row)

    def complete_job(self, entry_id: str, *, generation: int, lease_token: str, ai_markdown: str, ai_model: str, prompt_version: str, apply_markdown: bool = True) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None or row.deleted_at is not None or row.ai_generation != generation or row.lease_token != lease_token or row.ai_status != "processing" or not _lease_valid(row):
            return None
        row.ai_status = "done"
        row.ai_markdown = ai_markdown
        if apply_markdown and row.markdown_source in ("none", "ai"):
            row.markdown = ai_markdown
            row.markdown_source = "ai"
            row.version += 1
        row.ai_model = ai_model
        row.prompt_version = prompt_version
        row.ai_error_code = ""
        row.ai_error_message = ""
        row.lease_token = ""
        row.lease_until = None
        row.ai_completed_at = _utcnow()
        _touch(row)
        self.session.flush()
        return _to_domain(row)

    def fail_job(self, entry_id: str, *, generation: int, lease_token: str, error_code: str, error_message: str, retryable: bool = False, retry_delay_seconds: int = 10) -> WrongNotebookEntry | None:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None or row.deleted_at is not None or row.ai_generation != generation or row.lease_token != lease_token or row.ai_status != "processing" or not _lease_valid(row):
            return None
        now = _utcnow()
        if retryable and row.ai_attempts < self.MAX_AI_ATTEMPTS:
            row.ai_status = "pending"
            row.next_attempt_at = now + timedelta(seconds=max(0, int(retry_delay_seconds)))
        else:
            row.ai_status = "failed"
            row.ai_completed_at = now
        row.ai_error_code = (error_code or "")[:100]
        row.ai_error_message = (error_message or "")[:500]
        row.lease_token = ""
        row.lease_until = None
        _touch(row, now)
        self.session.flush()
        return _to_domain(row)

    def recover_leases(self) -> int:
        now = _utcnow()
        count = 0
        rows = list(self.session.scalars(select(WrongNotebookRow)))
        for row in rows:
            if row.ai_status == "processing" and row.deleted_at is None and row.lease_until is not None and row.lease_until < now:
                if row.ai_attempts < self.MAX_AI_ATTEMPTS:
                    row.ai_status = "pending"
                    row.next_attempt_at = now
                else:
                    row.ai_status = "failed"
                    row.ai_error_code = "worker_lost"
                    row.ai_error_message = "worker lease expired"
                    row.ai_completed_at = now
                row.lease_token = ""
                row.lease_until = None
                _touch(row, now)
                count += 1
            if row.cleanup_lease_token and row.cleanup_lease_until is not None and row.cleanup_lease_until < now:
                row.cleanup_lease_token = ""
                row.cleanup_lease_until = None
                row.next_cleanup_at = now
                _touch(row, now)
                count += 1
        self.session.flush()
        return count

    def claim_cleanup(self, lease_token: str, *, issued_max_age_hours: int = 24) -> WrongNotebookEntry | None:
        now = _utcnow()
        cutoff = now - timedelta(hours=max(1, int(issued_max_age_hours)))
        statement = (
            select(WrongNotebookRow)
            .where(
                ((WrongNotebookRow.deleted_at.is_not(None)) | ((WrongNotebookRow.upload_status == "issued") & (WrongNotebookRow.created_at < cutoff))),
                (WrongNotebookRow.next_cleanup_at.is_(None) | (WrongNotebookRow.next_cleanup_at <= now)),
                ((WrongNotebookRow.cleanup_lease_token == "") | WrongNotebookRow.cleanup_lease_until.is_(None) | (WrongNotebookRow.cleanup_lease_until < now)),
            )
            .order_by(WrongNotebookRow.next_cleanup_at, WrongNotebookRow.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = self.session.scalar(statement)
        if row is None:
            return None
        if row.deleted_at is None and row.upload_status == "issued":
            row.deleted_at = now
            row.upload_status = "failed"
            row.ai_status = "cancelled"
            row.ai_generation += 1
            row.lease_token = ""
            row.lease_until = None
        row.cleanup_lease_token = lease_token
        row.cleanup_lease_until = now + timedelta(seconds=60)
        row.next_cleanup_at = row.cleanup_lease_until
        _touch(row, now)
        self.session.flush()
        return _to_domain(row)

    def finish_cleanup(self, entry_id: str, *, success: bool, lease_token: str = "", retry_delay_seconds: int = 60) -> bool:
        row = self.session.get(WrongNotebookRow, entry_id)
        if row is None or (lease_token and row.cleanup_lease_token != lease_token):
            return False
        eligible = row.deleted_at is not None or row.upload_status in ("issued", "failed")
        if not eligible:
            return False
        if success:
            self.session.delete(row)
            return True
        row.object_delete_attempts += 1
        row.cleanup_lease_token = ""
        row.cleanup_lease_until = None
        delay = max(1, int(retry_delay_seconds)) * max(1, row.object_delete_attempts)
        row.next_cleanup_at = _utcnow() + timedelta(seconds=min(delay, 3600))
        _touch(row)
        return True

    def mark_orphaned(self, stu_ids: Iterable[str] | None = None) -> int:
        now = _utcnow()
        statement = select(WrongNotebookRow).where(WrongNotebookRow.deleted_at.is_(None))
        if stu_ids is not None:
            ids = list(stu_ids)
            if not ids:
                return 0
            statement = statement.where(WrongNotebookRow.stu_id.in_(ids))
        rows = list(self.session.scalars(statement))
        for row in rows:
            row.deleted_at = now
            row.ai_status = "cancelled"
            row.ai_generation += 1
            row.lease_token = ""
            row.lease_until = None
            row.next_cleanup_at = row.next_cleanup_at or now
            _touch(row, now)
        self.session.flush()
        return len(rows)


def _to_domain(row: WrongNotebookRow) -> WrongNotebookEntry:
    values = {column.name: getattr(row, column.name) for column in WrongNotebookRow.__table__.columns}
    for key in (
        "lease_until", "next_attempt_at", "ai_started_at", "ai_completed_at",
        "created_at", "updated_at", "deleted_at", "next_cleanup_at", "cleanup_lease_until",
    ):
        value = values.get(key)
        if value is not None and getattr(value, "tzinfo", None) is None:
            values[key] = value.replace(tzinfo=timezone.utc)
    return WrongNotebookEntry(**values)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _lease_valid(row: WrongNotebookRow) -> bool:
    """Validate the lease at finalize time, not only at claim time."""
    if row.lease_until is None:
        return False
    value = row.lease_until
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value > _utcnow()


def _touch(row: WrongNotebookRow, now: datetime | None = None) -> None:
    row.updated_at = now or _utcnow()
