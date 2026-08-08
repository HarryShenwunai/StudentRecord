"""Repository for intervention plans and follow-up records."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import Followup, Intervention


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InterventionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_intervention(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("intervention"))
        value.setdefault("status", "PLANNED")
        value.setdefault("created_at", _now())
        value.setdefault("updated_at", value["created_at"])
        self.session.add(Intervention(**_filtered(Intervention, value)))
        self.session.flush()
        return value

    def get_intervention(self, intervention_id: str) -> dict[str, Any] | None:
        return _as_dict(self.session.get(Intervention, intervention_id))

    def list_interventions(self, *, student_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        stmt = select(Intervention).order_by(Intervention.due_date, Intervention.created_at)
        if student_id is not None:
            stmt = stmt.where(Intervention.student_id == student_id)
        if status is not None:
            stmt = stmt.where(Intervention.status == status)
        return [_as_dict(row) for row in self.session.scalars(stmt)]

    def update_intervention(self, intervention_id: str, **changes: Any) -> dict[str, Any]:
        row = self.session.get(Intervention, intervention_id)
        if row is None:
            raise KeyError(intervention_id)
        for name, value in changes.items():
            if name in _columns(Intervention) and name != "id":
                setattr(row, name, value)
        row.updated_at = _now()
        self.session.flush()
        return _as_dict(row)

    def add_followup(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("followup"))
        value.setdefault("status", "PLANNED")
        value.setdefault("created_at", _now())
        self.session.add(Followup(**_filtered(Followup, value)))
        self.session.flush()
        return value

    def get_followup(self, followup_id: str) -> dict[str, Any] | None:
        return _as_dict(self.session.get(Followup, followup_id))

    def list_followups(self, intervention_id: str) -> list[dict[str, Any]]:
        stmt = select(Followup).where(Followup.intervention_id == intervention_id).order_by(Followup.scheduled_at, Followup.created_at)
        return [_as_dict(row) for row in self.session.scalars(stmt)]

    def update_followup(self, followup_id: str, **changes: Any) -> dict[str, Any]:
        row = self.session.get(Followup, followup_id)
        if row is None:
            raise KeyError(followup_id)
        for name, value in changes.items():
            if name in _columns(Followup) and name != "id":
                setattr(row, name, value)
        self.session.flush()
        return _as_dict(row)


def _columns(cls) -> set[str]:
    return {column.name for column in cls.__table__.columns}


def _filtered(cls, value: dict[str, Any]) -> dict[str, Any]:
    return {name: item for name, item in value.items() if name in _columns(cls)}


def _as_dict(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
