"""Process RESPONSE_CHANGED outbox events.

Run with ``python -m workers.mastery_worker`` from the application directory.

First-round note: the web app drains a process-local MemoryAssessmentStore
inline when ``MASTERY_SHADOW_ENABLED=1``. This worker claims PostgreSQL outbox
rows with ``SKIP LOCKED`` and is ready for an ORM-backed rebuild adapter.
Until that adapter lands, claimed RESPONSE_CHANGED events are released with a
retryable error so raw responses remain intact.
"""

from __future__ import annotations

import logging
import os
import time
import uuid

from infrastructure.persistence.outbox_repository import (
    claim_batch,
    mark_done,
    mark_failed,
)
from infrastructure.persistence.session import create_engine_from_url

LOG = logging.getLogger(__name__)
LEASE_SECONDS = 90
IDLE_SECONDS = 2.0


def run_loop(database_url: str) -> None:
    """Continuously claim outbox events using FOR UPDATE SKIP LOCKED."""
    engine = create_engine_from_url(database_url)
    worker_id = f"mastery-{uuid.uuid4().hex}"
    try:
        while True:
            with engine.begin() as conn:
                events = claim_batch(conn, 20, worker_id, LEASE_SECONDS)
            if not events:
                time.sleep(IDLE_SECONDS)
                continue
            for event in events:
                if event["event_type"] != "RESPONSE_CHANGED":
                    with engine.begin() as conn:
                        mark_done(conn, event["id"], worker_id)
                    continue
                with engine.begin() as conn:
                    mark_failed(
                        conn,
                        event["id"],
                        worker_id,
                        "ORM mastery rebuild adapter pending; use inline MemoryAssessmentStore drain",
                    )
    finally:
        engine.dispose()


def main() -> int:
    if os.environ.get("MASTERY_WORKER_ENABLED", "0") != "1":
        LOG.info("mastery worker disabled (set MASTERY_WORKER_ENABLED=1)")
        return 0
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url or database_url == "memory://":
        LOG.error("MASTERY_WORKER_ENABLED requires a PostgreSQL DATABASE_URL")
        return 1
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    run_loop(database_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
