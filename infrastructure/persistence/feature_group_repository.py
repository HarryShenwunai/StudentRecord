"""Repository for administrator-controlled feature groups."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import FeatureGroupConfig


GROUPS = (
    "assessment_mastery",
    "diagnosis_intervention",
    "ability_profile",
    "parent_workspace",
)


class FeatureGroupRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, group_key: str) -> dict[str, Any] | None:
        return _as_dict(self.session.scalar(select(FeatureGroupConfig).where(FeatureGroupConfig.group_key == group_key)))

    def list(self) -> list[dict[str, Any]]:
        return [_as_dict(row) for row in self.session.scalars(select(FeatureGroupConfig).order_by(FeatureGroupConfig.group_key))]

    def set(self, group_key: str, *, enabled: bool, force_off: bool = False,
            readiness: str = "NOT_READY", reason: str | None = None,
            updated_by: str | None = None) -> dict[str, Any]:
        if group_key not in GROUPS:
            raise ValueError("unknown feature group")
        row = self.session.scalar(select(FeatureGroupConfig).where(FeatureGroupConfig.group_key == group_key))
        if row is None:
            row = FeatureGroupConfig(
                id=f"feature-group-{uuid.uuid4().hex}", group_key=group_key,
                enabled=bool(enabled), force_off=bool(force_off), readiness=readiness,
                reason=reason, updated_by=updated_by,
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
            self.session.add(row)
        else:
            row.enabled = bool(enabled)
            row.force_off = bool(force_off)
            row.readiness = readiness
            row.reason = reason
            row.updated_by = updated_by
            row.updated_at = datetime.now(timezone.utc).isoformat()
        self.session.flush()
        return _as_dict(row)


def _as_dict(row: FeatureGroupConfig | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
