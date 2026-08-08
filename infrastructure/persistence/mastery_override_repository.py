"""Repository for proposed, approved and revoked mastery overrides."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import MasteryOverride


def _id() -> str:
    return f"mastery-override-{uuid.uuid4().hex}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class MasteryOverrideRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id())
        value.setdefault("status", "PENDING_APPROVAL")
        value.setdefault("created_at", _now())
        self.session.add(MasteryOverride(**_filtered(value)))
        self.session.flush()
        return value

    def get(self, override_id: str) -> dict[str, Any] | None:
        return _as_dict(self.session.get(MasteryOverride, override_id))

    def list(self, *, student_id: str | None = None, knowledge_point_id: str | None = None) -> list[dict[str, Any]]:
        stmt = select(MasteryOverride).order_by(MasteryOverride.created_at.desc())
        if student_id is not None:
            stmt = stmt.where(MasteryOverride.student_id == student_id)
        if knowledge_point_id is not None:
            stmt = stmt.where(MasteryOverride.knowledge_point_id == knowledge_point_id)
        return [_as_dict(row) for row in self.session.scalars(stmt)]

    def approve(self, override_id: str, *, approver_id: str) -> dict[str, Any]:
        row = self.session.get(MasteryOverride, override_id)
        if row is None:
            raise KeyError(override_id)
        row.status = "APPROVED"
        row.approver_id = approver_id
        row.effective_value = row.override_value
        row.updated_at = _now()
        self.session.flush()
        return _as_dict(row)

    def revoke(self, override_id: str) -> dict[str, Any]:
        row = self.session.get(MasteryOverride, override_id)
        if row is None:
            raise KeyError(override_id)
        row.status = "REVOKED"
        row.revoked_at = _now()
        row.effective_value = row.calculated_value
        row.updated_at = _now()
        self.session.flush()
        return _as_dict(row)

    def effective(self, student_id: str, knowledge_point_id: str, *, now: datetime | None = None) -> dict[str, Any] | None:
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            now = now.replace(tzinfo=timezone.utc)
        rows = self.list(student_id=student_id, knowledge_point_id=knowledge_point_id)
        for row in rows:
            if row.get("status") != "APPROVED":
                continue
            starts = _parse(row.get("effective_from"))
            expires = _parse(row.get("expires_at"))
            if starts and now < starts:
                continue
            if expires and now >= expires:
                continue
            return row
        return None


def _columns() -> set[str]:
    return {column.name for column in MasteryOverride.__table__.columns}


def _filtered(value: dict[str, Any]) -> dict[str, Any]:
    return {name: item for name, item in value.items() if name in _columns()}


def _as_dict(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
