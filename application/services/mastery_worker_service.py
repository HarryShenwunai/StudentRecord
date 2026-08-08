"""Application entry point for the mastery outbox worker.

The process adapter deliberately contains no SQL or engine/session imports.
Those details are owned by the UoW/repository layer so a future mastery
rebuild implementation can be swapped in without changing the worker process.
"""

from __future__ import annotations

import time
import uuid
import os
from datetime import datetime, timezone
from collections.abc import Callable

from application.services.worker_services import (
    ClaimWorkService, ProcessMasteryEventService, RetryDeadLetterService, sanitize_error,
)
from application.services.worker_heartbeat_service import WorkerHeartbeatService
from application.services.ability_service import AbilityAggregationService
from application.feature_flags import validate_feature_flags


LEASE_SECONDS = 90
IDLE_SECONDS = 2.0


def run_mastery_outbox_loop(
    database_url: str | None = None,
    *,
    store=None,
    sleep: Callable[[float], None] = time.sleep,
    stop: Callable[[], bool] | None = None,
) -> None:
    """Claim and settle outbox events through application services only."""
    validate_feature_flags()
    worker_id = f"mastery-{uuid.uuid4().hex}"
    if store is None:
        raise RuntimeError("mastery worker composition must inject a repository-backed store")
    uow_factory = store.uow_factory
    claim_service = ClaimWorkService(uow_factory, store=store)
    process_service = ProcessMasteryEventService(uow_factory, store=store)
    process_service.ability_service = AbilityAggregationService(uow_factory)
    heartbeat_service = WorkerHeartbeatService(uow_factory)
    started_at = datetime.now(timezone.utc)
    try:
        while True:
            if stop is not None and stop():
                return
            heartbeat_service.touch(
                "mastery", worker_id, os.environ.get("APP_CODE_VERSION", "dev"),
                started_at=started_at,
            )
            events = claim_service.claim(limit=20, worker_id=worker_id, lease_seconds=LEASE_SECONDS)
            if not events:
                sleep(IDLE_SECONDS)
                continue
            for event in events:
                if stop is not None and stop():
                    return
                try:
                    process_service.process(event, worker_id=worker_id)
                except Exception as exc:
                    # Failure settlement is deliberately repository-owned and
                    # separate from the processing transaction.  A lost lease
                    # results in no mark-done and the next claim can recover it.
                    from application.errors import LeaseLostError
                    if isinstance(exc, LeaseLostError):
                        continue
                    with uow_factory() as uow:
                        assert uow.repositories is not None
                        uow.repositories.outbox.mark_failed(
                            event["id"], worker_id, sanitize_error(exc)
                        )
                        uow.commit()
    finally:
        store.close()
