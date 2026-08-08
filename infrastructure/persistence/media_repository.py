"""Private media metadata repository; object bytes remain in ObjectStorage."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import PrivateMediaObject


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PrivateMediaRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", f"media-{uuid.uuid4().hex}")
        value.setdefault("status", "ACTIVE")
        value.setdefault("created_at", _now())
        self.session.add(PrivateMediaObject(**_filtered(value)))
        self.session.flush()
        return value

    def get(self, media_id: str, *, include_deleted: bool = False) -> dict[str, Any] | None:
        row = self.session.get(PrivateMediaObject, media_id)
        if row is None or (not include_deleted and row.status == "DELETED"):
            return None
        return _as_dict(row)

    def get_by_key(self, object_key: str, *, include_deleted: bool = False) -> dict[str, Any] | None:
        row = self.session.scalar(select(PrivateMediaObject).where(PrivateMediaObject.object_key == object_key))
        if row is None or (not include_deleted and row.status == "DELETED"):
            return None
        return _as_dict(row)

    def list_for_scope(self, scope: str, scope_id: str | None = None) -> list[dict[str, Any]]:
        statement = select(PrivateMediaObject).where(
            PrivateMediaObject.scope == scope,
            PrivateMediaObject.status != "DELETED",
        )
        if scope_id is not None:
            statement = statement.where(PrivateMediaObject.scope_id == scope_id)
        return [_as_dict(row) for row in self.session.scalars(statement.order_by(PrivateMediaObject.created_at.desc()))]

    def list_expired(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """Return active/pending objects whose retention window has elapsed.

        Expiry cleanup is an explicit command concern.  Read queries must not
        mutate metadata merely because a caller looked at an object.
        """
        now = datetime.now(timezone.utc)
        # ``retention_until`` is intentionally stored as an ISO string for
        # compatibility with the classic SQLite schema.  Parse it here rather
        # than relying on backend-specific implicit casts (which differ for
        # PostgreSQL text columns and SQLite datetime literals).
        statement = select(PrivateMediaObject).where(
            PrivateMediaObject.status != "DELETED",
            PrivateMediaObject.retention_until.is_not(None),
        ).order_by(PrivateMediaObject.retention_until, PrivateMediaObject.id)
        rows: list[dict[str, Any]] = []
        for row in self.session.scalars(statement):
            value = row.retention_until
            try:
                stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                if stamp <= now:
                    rows.append(_as_dict(row))
            except (TypeError, ValueError):
                continue
            if len(rows) >= max(1, min(int(limit), 500)):
                break
        return rows

    def soft_delete(self, media_id: str) -> dict[str, Any] | None:
        row = self.session.get(PrivateMediaObject, media_id)
        if row is None:
            return None
        row.status = "DELETED"
        row.deleted_at = _now()
        self.session.flush()
        return _as_dict(row)

    def mark_review(self, media_id: str) -> dict[str, Any] | None:
        row = self.session.get(PrivateMediaObject, media_id)
        if row is None:
            return None
        row.status = "PENDING_REVIEW"
        self.session.flush()
        return _as_dict(row)

    def mark_active(self, media_id: str) -> dict[str, Any] | None:
        row = self.session.get(PrivateMediaObject, media_id)
        if row is None:
            return None
        row.status = "ACTIVE"
        self.session.flush()
        return _as_dict(row)


def _filtered(value: dict[str, Any]) -> dict[str, Any]:
    names = {column.name for column in PrivateMediaObject.__table__.columns}
    return {key: item for key, item in value.items() if key in names}


def _as_dict(row: PrivateMediaObject | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
