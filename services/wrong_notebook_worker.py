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
        backend.set_setting(WORKER_HEARTBEAT_KEY, _utc_iso())
        _logger.info("wrong_notebook.worker_heartbeat")
    except Exception:  # noqa: BLE001
        _logger.warning("wrong_notebook.worker_heartbeat_failed")


def emit_queue_metrics(backend: Any) -> None:
    try:
        pending = int(
            backend.count_wrong_notebook_entries(ai_status="pending") or 0
        )
        processing = int(
            backend.count_wrong_notebook_entries(ai_status="processing") or 0
        )
        oldest_age = 0
        now = datetime.now(timezone.utc)
        rows = backend.list_wrong_notebook_entries(
            ai_status="pending", limit=50, offset=0, light=True
        )
        for entry in rows:
            if entry.next_attempt_at is not None:
                age = int((now - entry.next_attempt_at).total_seconds())
                if age > oldest_age:
                    oldest_age = age
            elif entry.created_at is not None:
                age = int((now - entry.created_at).total_seconds())
                if age > oldest_age:
                    oldest_age = age
        _logger.info(
            "wrong_notebook.queue_metrics pending=%s processing=%s oldest_pending_s=%s",
            pending,
            processing,
            oldest_age,
        )
    except Exception:  # noqa: BLE001
        _logger.warning("wrong_notebook.queue_metrics_failed")


def recover_leases(backend: Any) -> int:
    try:
        return int(backend.recover_wrong_notebook_leases() or 0)
    except Exception:  # noqa: BLE001
        _logger.warning("wrong_notebook.lease_recover_failed")
        return 0


def run_cleanup_batch(backend: Any, *, storage_client: Any = None) -> int:
    from services import object_storage_service
    from services.object_storage_service import ObjectStorageError

    done = 0
    for _ in range(CLEANUP_BATCH):
        lease_token = uuid.uuid4().hex
        try:
            entry = backend.claim_wrong_notebook_cleanup(lease_token)
        except Exception:  # noqa: BLE001
            _logger.warning("wrong_notebook.cleanup_claim_failed")
            break
        if entry is None:
            break

        ok = True
        try:
            object_storage_service.delete_object(
                entry.object_key, client=storage_client
            )
        except ObjectStorageError:
            ok = False
            _logger.warning(
                "wrong_notebook.object_cleanup entry_id=%s success=0",
                entry.id,
            )
        try:
            backend.finish_wrong_notebook_cleanup(
                entry.id,
                success=ok,
                lease_token=lease_token,
                retry_delay_seconds=60,
            )
        except Exception:  # noqa: BLE001
            _logger.warning(
                "wrong_notebook.object_cleanup_db_failed entry_id=%s", entry.id
            )
            continue
        if ok:
            done += 1
            _logger.info(
                "wrong_notebook.object_cleanup entry_id=%s success=1",
                entry.id,
            )
    return done


def process_job(backend: Any, entry: Any, *, storage_client: Any = None) -> None:
    """Run AI for a claimed entry. Must not hold a DB transaction."""
    from services import object_storage_service, wrong_notebook_ai_service
    from services.object_storage_service import ObjectStorageError
    from services.wrong_notebook_ai_service import (
        RETRYABLE_CODES,
        WrongNotebookAIError,
    )

    entry_id = entry.id
    generation = entry.ai_generation
    lease_token = entry.lease_token
    started = time.monotonic()

    _logger.info(
        "wrong_notebook.job_claimed entry_id=%s generation=%s attempt=%s",
        entry_id,
        generation,
        entry.ai_attempts,
    )

    # School grade context (best-effort; never fail the job for missing student).
    school_grade = ""
    try:
        data = backend.load_app_data()
        for stu in data.students:
            if stu.id == entry.stu_id:
                school_grade = getattr(stu, "grade", "") or ""
                break
    except Exception:  # noqa: BLE001
        school_grade = ""

    try:
        image_url = object_storage_service.generate_presigned_get(
            entry.object_key,
            expires_in=object_storage_service.GET_AI_TTL_SECONDS,
            client=storage_client,
        )
    except ObjectStorageError as exc:
        transient = exc.code in (
            object_storage_service.ERR_TEMPORARY,
            object_storage_service.ERR_NOT_CONFIGURED,
            object_storage_service.ERR_SIGN,
        )
        missing = exc.code == object_storage_service.ERR_OBJECT_MISSING
        backend.fail_wrong_notebook_job(
            entry_id,
            generation=generation,
            lease_token=lease_token,
            error_code="image_missing" if missing else exc.code,
            error_message=exc.message or "原图不可用",
            retryable=transient,
            retry_delay_seconds=retry_delay_seconds(entry.ai_attempts),
        )
        _logger.info(
            "wrong_notebook.job_failed entry_id=%s generation=%s code=%s duration_ms=%s",
            entry_id,
            generation,
            "image_missing" if missing else exc.code,
            int((time.monotonic() - started) * 1000),
        )
        return

    try:
        result = wrong_notebook_ai_service.transcribe_from_image_url(
            backend,
            image_url,
            school_grade=school_grade,
        )
    except WrongNotebookAIError as exc:
        retryable = exc.retryable and exc.code in RETRYABLE_CODES
        delay = retry_delay_seconds(entry.ai_attempts)
        if exc.code == "rate_limited":
            delay = min(60, max(1, exc.retry_after or delay))
        updated = backend.fail_wrong_notebook_job(
            entry_id,
            generation=generation,
            lease_token=lease_token,
            error_code=exc.code,
            error_message=exc.message,
            retryable=retryable,
            retry_delay_seconds=delay,
        )
        event = "wrong_notebook.job_retry"
        if updated is None or (updated and updated.ai_status == "failed"):
            event = "wrong_notebook.job_failed"
        _logger.info(
            "%s entry_id=%s generation=%s attempt=%s code=%s duration_ms=%s",
            event,
            entry_id,
            generation,
            entry.ai_attempts,
            exc.code,
            int((time.monotonic() - started) * 1000),
        )
        return

    updated = backend.complete_wrong_notebook_job(
        entry_id,
        generation=generation,
        lease_token=lease_token,
        ai_markdown=result.markdown,
        ai_model=result.model,
        prompt_version=result.prompt_version,
    )
    if updated is None:
        _logger.info(
            "wrong_notebook.job_stale_discard entry_id=%s generation=%s",
            entry_id,
            generation,
        )
        return
    _logger.info(
        "wrong_notebook.job_done entry_id=%s generation=%s duration_ms=%s",
        entry_id,
        generation,
        result.duration_ms or int((time.monotonic() - started) * 1000),
    )


def run_loop(
    backend: Any,
    *,
    stop: Optional[_StopFlag] = None,
    storage_client: Any = None,
    max_iterations: Optional[int] = None,
) -> None:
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
                backend.mark_orphaned_wrong_notebook_entries()
            except Exception:  # noqa: BLE001
                _logger.warning("wrong_notebook.orphan_reconcile_failed")
            last_orphan = now

        recover_leases(backend)
        run_cleanup_batch(backend, storage_client=storage_client)

        if flag.stopping:
            break

        lease_token = uuid.uuid4().hex
        try:
            claimed = backend.claim_wrong_notebook_job(lease_token)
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
