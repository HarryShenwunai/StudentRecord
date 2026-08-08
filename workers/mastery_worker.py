"""Process RESPONSE_CHANGED outbox events through application services."""

from __future__ import annotations

import logging
import os
from application.persistence_runtime import build_assessment_store
from application.services.mastery_worker_service import run_mastery_outbox_loop

LOG = logging.getLogger(__name__)
def run_loop(database_url: str) -> None:
    """Continuously process events through the application service boundary."""
    store = build_assessment_store(database_url)
    try:
        run_mastery_outbox_loop(database_url, store=store)
    finally:
        store.close()


def main() -> int:
    if os.environ.get("MASTERY_WORKER_ENABLED", "0") != "1":
        LOG.info("mastery worker disabled (set MASTERY_WORKER_ENABLED=1)")
        return 0
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url or database_url == "memory://":
        LOG.error("MASTERY_WORKER_ENABLED requires a PostgreSQL DATABASE_URL")
        return 1
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    try:
        run_loop(database_url)
    except Exception as exc:  # noqa: BLE001
        LOG.error("mastery worker database readiness failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
