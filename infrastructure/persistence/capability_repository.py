"""Persistence for explicit user capability choices."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import UserCapabilityPreference


CHOICES = frozenset({"external", "local", "disabled"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class CapabilityPreferenceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, user_id: str, capability: str) -> dict[str, Any] | None:
        row = self.session.scalar(select(UserCapabilityPreference).where(
            UserCapabilityPreference.user_id == user_id,
            UserCapabilityPreference.capability == capability,
        ))
        return _as_dict(row)

    def list_for_user(self, user_id: str) -> list[dict[str, Any]]:
        rows = self.session.scalars(select(UserCapabilityPreference).where(
            UserCapabilityPreference.user_id == user_id,
        ).order_by(UserCapabilityPreference.capability))
        return [_as_dict(row) for row in rows]

    def set(self, user_id: str, capability: str, choice: str, *, value: str | None = None) -> dict[str, Any]:
        if choice not in CHOICES:
            raise ValueError("choice must be external, local, or disabled")
        now = _now()
        row = self.session.scalar(select(UserCapabilityPreference).where(
            UserCapabilityPreference.user_id == user_id,
            UserCapabilityPreference.capability == capability,
        ))
        if row is None:
            row = UserCapabilityPreference(
                id=f"cap-pref-{uuid.uuid4().hex}", user_id=user_id,
                capability=capability, choice=choice, value=value,
                selected_at=now, updated_at=now,
            )
            self.session.add(row)
        else:
            row.choice = choice
            row.value = value
            row.selected_at = row.selected_at or now
            row.updated_at = now
        self.session.flush()
        return _as_dict(row)


def _as_dict(row: UserCapabilityPreference | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
