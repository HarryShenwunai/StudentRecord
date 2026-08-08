"""Durable wrong-notebook worker: claim, AI URL mode, lease recovery, cleanup.

Run as a separate process::

    python -m services.wrong_notebook_worker
"""

from __future__ import annotations

import logging
import os
import random
import signal
import sys
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

_logger = logging.getLogger(__name__)

LEASE_SECONDS = 90
IDLE_SLEEP_MIN = 1.0
IDLE_SLEEP_MAX = 5.0
HEARTBEAT_EVERY = 30.0
METRICS_EVERY = 60.0
CLEANUP_BATCH = 10
ORPHAN_EVERY = 120.0
SIGTERM_AI_WAIT = 50.0
MAX_AI_ATTEMPTS = 3

WORKER_HEARTBEAT_KEY = "wrong_notebook.worker_heartbeat"


def _application_worker(backend: Any):
    """Compose infrastructure ports once at the process boundary."""
    from application.services.wrong_notebook_worker_service import WrongNotebookWorkerApplicationService
    from infrastructure.wrong_notebook_worker_adapters import (
        build_wrong_notebook_media_storage,
        build_wrong_notebook_worker_ports,
    )

    storage_port, remote_ai_port = build_wrong_notebook_worker_ports()
    return WrongNotebookWorkerApplicationService(
        backend,
        media_storage=build_wrong_notebook_media_storage(),
        storage_port=storage_port,
        remote_ai_port=remote_ai_port,
    )


def retry_delay_seconds(ai_attempts: int) -> int:
    """Backoff after failed attempt N: ~30s then ~120s, plus jitter."""
    base = 30 if int(ai_attempts) <= 1 else 120
    jitter = random.randint(0, max(1, base // 5))
    return base + jitter


class _StopFlag:
    def __init__(self) -> None:
        self.stopping = False

    def request_stop(self, *_args: Any) -> None:
        self.stopping = True


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _setup_logging() -> None:
    level = (os.environ.get("LOG_LEVEL") or "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def write_heartbeat(backend: Any) -> None:
    try:
        _application_worker(backend).heartbeat(
            instance_id=os.environ.get("WORKER_INSTANCE_ID") or "wrong-notebook-worker",
            version=os.environ.get("WORKER_VERSION") or "",
        )
        _logger.info("wrong_notebook.worker_heartbeat")
    except Exception:  # noqa: BLE001
        _logger.warning("wrong_notebook.worker_heartbeat_failed")


def emit_queue_metrics(backend: Any) -> None:
    try:
        metrics = _application_worker(backend).queue_metrics()
        _logger.info(
            "wrong_notebook.queue_metrics pending=%s processing=%s oldest_pending_s=%s",
            metrics["pending"], metrics["processing"], metrics["oldest_pending_s"],
        )
    except Exception:  # noqa: BLE001
        _logger.warning("wrong_notebook.queue_metrics_failed")


def recover_leases(backend: Any) -> int:
    try:
        return _application_worker(backend).recover_leases()
    except Exception:  # noqa: BLE001
        _logger.warning("wrong_notebook.lease_recover_failed")
        return 0


def run_cleanup_batch(backend: Any, *, storage_client: Any = None) -> int:
    try:
        return _application_worker(backend).cleanup_batch(
            storage_client=storage_client, batch_size=CLEANUP_BATCH,
        )
    except Exception:  # noqa: BLE001
        _logger.warning("wrong_notebook.cleanup_claim_failed")
        return 0


def process_job(backend: Any, entry: Any, *, storage_client: Any = None) -> None:
    """Run AI for a claimed entry through the application/UoW boundary."""
    _application_worker(backend).process(
        entry, storage_client=storage_client,
        retry_delay_seconds=retry_delay_seconds(entry.ai_attempts),
    )


def run_loop(
    backend: Any,
    *,
    stop: Optional[_StopFlag] = None,
    storage_client: Any = None,
    max_iterations: Optional[int] = None,
) -> None:
    service = _application_worker(backend)
    flag = stop or _StopFlag()
    idle = IDLE_SLEEP_MIN
    last_heartbeat = 0.0
    last_metrics = 0.0
    last_orphan = 0.0
    iterations = 0

    while not flag.stopping:
        if max_iterations is not None and iterations >= max_iterations:
            break
        iterations += 1
        now = time.monotonic()

        if now - last_heartbeat >= HEARTBEAT_EVERY:
            write_heartbeat(backend)
            last_heartbeat = now
        if now - last_metrics >= METRICS_EVERY:
            emit_queue_metrics(backend)
            last_metrics = now
        if now - last_orphan >= ORPHAN_EVERY:
            try:
                service.mark_orphaned()
            except Exception:  # noqa: BLE001
                _logger.warning("wrong_notebook.orphan_reconcile_failed")
            last_orphan = now

        recover_leases(backend)
        run_cleanup_batch(backend, storage_client=storage_client)

        if flag.stopping:
            break

        try:
            claimed = service.claim()
        except Exception:  # noqa: BLE001
            _logger.warning("wrong_notebook.claim_failed")
            claimed = None

        if claimed is None:
            time.sleep(idle)
            idle = min(IDLE_SLEEP_MAX, idle + 0.5)
            continue

        idle = IDLE_SLEEP_MIN
        process_job(backend, claimed, storage_client=storage_client)

    _logger.info("wrong_notebook.worker_stopped")


def main(argv: Optional[list] = None) -> int:
    # Ensure app package imports resolve when launched via -m.
    app_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if app_root not in sys.path:
        sys.path.insert(0, app_root)

    from utils import load_dotenv_file

    load_dotenv_file(os.path.join(app_root, ".env"))
    _setup_logging()

    from db.factory import normalize_database_url, try_create_backend

    url = normalize_database_url()
    if not url:
        _logger.error("DATABASE_URL 未设置，Worker 无法启动")
        return 1
    backend, err = try_create_backend(url)
    if backend is None:
        _logger.error("数据库连接失败：%s", err or "unknown")
        return 1

    flag = _StopFlag()

    def _handle_sigterm(*_a: Any) -> None:
        _logger.info("wrong_notebook.worker_sigterm")
        flag.request_stop()

    signal.signal(signal.SIGTERM, _handle_sigterm)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, _handle_sigterm)

    _logger.info("wrong_notebook.worker_started")
    try:
        run_loop(backend, stop=flag)
    finally:
        try:
            backend.close()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
