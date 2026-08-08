"""Read-only worker/queue dashboard and audited retry commands."""

from __future__ import annotations

from typing import Any, Iterable

from application.services.worker_services import RetryDeadLetterService


class JobAdminService:
    def __init__(self, target) -> None:
        self.uow_factory = getattr(target, "uow_factory", target)
        self.retry_service = RetryDeadLetterService(self.uow_factory)

    def dashboard(self, *, max_age_seconds: int = 180) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            heartbeat_rows = [
                uow.repositories.worker_heartbeats.as_dict(
                    row, max_age_seconds=max_age_seconds,
                )
                for row in uow.repositories.worker_heartbeats.list()
            ]
            return {
                "heartbeats": heartbeat_rows,
                "workers_online": sum(1 for row in heartbeat_rows if row["online"]),
                "queue": uow.repositories.outbox.dashboard(),
            }

    def retry(self, event_id: str, *, actor_id: str, request_id: str | None = None):
        return self.retry_service.retry(event_id, actor_id=actor_id, request_id=request_id)

    def retry_many(self, event_ids: Iterable[str], *, actor_id: str, request_id: str | None = None) -> int:
        return len(self.retry_service.retry_many(event_ids, actor_id=actor_id, request_id=request_id))
