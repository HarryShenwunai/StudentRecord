"""Mastery override workflow vocabulary and effective-value rule."""

from __future__ import annotations

from datetime import datetime
from enum import Enum


class MasteryOverrideStatus(str, Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REVOKED = "REVOKED"
    CALCULATED = "CALCULATED"


def effective_value(*, calculated: float | None, override: float | None,
                    status: str, effective_from: datetime | None = None,
                    expires_at: datetime | None = None, now: datetime | None = None) -> float | None:
    now = now or datetime.now().astimezone()
    if status != MasteryOverrideStatus.APPROVED:
        return calculated
    if effective_from is not None and now < effective_from:
        return calculated
    if expires_at is not None and now >= expires_at:
        return calculated
    return override if override is not None else calculated
