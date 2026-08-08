"""Persistence operations for worker liveness records."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import WorkerHeartbeat


class WorkerHeartbeatRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def touch(
        self,
        worker_type: str,
        instance_id: str,
        version: str,
        *,
        started_at: datetime | None = None,
        now: datetime | None = None,
    ) -> WorkerHeartbeat:
        now = now or datetime.now(timezone.utc)
        row = self.session.scalar(select(WorkerHeartbeat).where(
            WorkerHeartbeat.worker_type == worker_type,
            WorkerHeartbeat.instance_id == instance_id,
        ))
        if row is None:
            row = WorkerHeartbeat(
                id=str(uuid.uuid4()), worker_type=worker_type,
                instance_id=instance_id, version=version,
                started_at=started_at or now, last_seen=now,
            )
            self.session.add(row)
        else:
            row.version = version
            row.last_seen = now
            if started_at is not None:
                row.started_at = started_at
        return row

    upsert = touch

    def list(self) -> list[WorkerHeartbeat]:
        return list(self.session.scalars(select(WorkerHeartbeat).order_by(WorkerHeartbeat.worker_type, WorkerHeartbeat.instance_id)))

    def get(self, worker_type: str, instance_id: str) -> WorkerHeartbeat | None:
        return self.session.scalar(select(WorkerHeartbeat).where(
            WorkerHeartbeat.worker_type == worker_type,
            WorkerHeartbeat.instance_id == instance_id,
        ))

    def healthy(self, worker_type: str, *, max_age_seconds: int = 180, now: datetime | None = None) -> bool:
        """Return liveness for one worker class only.

        Readiness consumers must never let an unrelated worker (for example
        wrong-notebook) satisfy the mastery processing gate.
        """
        now = now or datetime.now(timezone.utc)
        rows = list(self.session.scalars(select(WorkerHeartbeat).where(
            WorkerHeartbeat.worker_type == worker_type,
        )))
        return any(row.last_seen and (_as_utc(now) - _as_utc(row.last_seen)) <= timedelta(seconds=max_age_seconds) for row in rows)

    def latest_seen(self, worker_type: str) -> datetime | None:
        rows = list(self.session.scalars(select(WorkerHeartbeat).where(
            WorkerHeartbeat.worker_type == worker_type,
        )))
        return max((row.last_seen for row in rows if row.last_seen), default=None)

    is_healthy = healthy

    @staticmethod
    def as_dict(row: WorkerHeartbeat, *, now: datetime | None = None, max_age_seconds: int = 180) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        age = max(0.0, (_as_utc(now) - _as_utc(row.last_seen)).total_seconds()) if row.last_seen else None
        return {
            "id": row.id,
            "worker_type": row.worker_type,
            "instance_id": row.instance_id,
            "version": row.version,
            "started_at": row.started_at,
            "last_seen": row.last_seen,
            "online": age is not None and age <= max_age_seconds,
            "age_seconds": age,
        }


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
