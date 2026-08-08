"""Application commands and queries for worker liveness."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


class WorkerHeartbeatService:
    def __init__(self, uow_factory) -> None:
        self.uow_factory = uow_factory

    def touch(
        self,
        worker_type: str,
        instance_id: str | None = None,
        version: str = "",
        *,
        instance: str | None = None,
        started_at: datetime | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        instance_id = instance_id or instance
        if not instance_id:
            raise ValueError("worker instance is required")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.worker_heartbeats.touch(
                worker_type, instance_id, version, started_at=started_at, now=now,
            )
            uow.commit()
            return uow.repositories.worker_heartbeats.as_dict(row, now=now or datetime.now(timezone.utc))

    heartbeat = touch

    def status(self, *, max_age_seconds: int = 180, now: datetime | None = None) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            return [
                uow.repositories.worker_heartbeats.as_dict(
                    row, now=now or datetime.now(timezone.utc), max_age_seconds=max_age_seconds,
                )
                for row in uow.repositories.worker_heartbeats.list()
            ]
