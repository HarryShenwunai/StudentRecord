"""Transactional outbox operations with lease-based PostgreSQL claiming."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from sqlalchemy import Connection, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import OutboxEvent


def claim_batch(
    conn: Connection,
    limit: int,
    worker_id: str,
    lease_seconds: int,
) -> Sequence[Mapping[str, Any]]:
    """Lease unprocessed events atomically; PostgreSQL workers do not block."""
    statement = text(
        """
        WITH candidates AS (
            SELECT id
            FROM outbox_events
            WHERE processed_at IS NULL
              AND (lease_until IS NULL OR lease_until < NOW())
            ORDER BY created_at, id
            FOR UPDATE SKIP LOCKED
            LIMIT :limit
        )
        UPDATE outbox_events AS event
        SET lease_token = :worker_id,
            lease_until = NOW() + make_interval(secs => :lease_seconds),
            attempt_count = event.attempt_count + 1
        FROM candidates
        WHERE event.id = candidates.id
        RETURNING event.*
        """
    )
    return conn.execute(
        statement,
        {"limit": limit, "worker_id": worker_id, "lease_seconds": lease_seconds},
    ).mappings().all()


def mark_done(conn: Connection, event_id: str, worker_id: str) -> bool:
    """Mark an event processed only when it remains owned by this worker."""
    result = conn.execute(
        text(
            """
            UPDATE outbox_events
            SET processed_at = NOW(), lease_token = NULL, lease_until = NULL,
                last_error = NULL
            WHERE id = :event_id AND processed_at IS NULL
              AND lease_token = :worker_id
            """
        ),
        {"event_id": event_id, "worker_id": worker_id},
    )
    return result.rowcount == 1


def mark_failed(
    conn: Connection, event_id: str, worker_id: str, error: str, retry_seconds: int = 30
) -> bool:
    """Release a leased event for retry after a bounded delay."""
    result = conn.execute(
        text(
            """
            UPDATE outbox_events
            SET last_error = :error, lease_token = NULL,
                lease_until = NOW() + make_interval(secs => :retry_seconds)
            WHERE id = :event_id AND processed_at IS NULL
              AND lease_token = :worker_id
            """
        ),
        {
            "event_id": event_id,
            "worker_id": worker_id,
            "error": error[:4000],
            "retry_seconds": retry_seconds,
        },
    )
    return result.rowcount == 1


def enqueue(session: Session, event: Mapping[str, Any]) -> OutboxEvent:
    """Add an event once per idempotency key and return the canonical row."""
    key = str(event["idempotency_key"])
    existing = session.scalar(
        select(OutboxEvent).where(OutboxEvent.idempotency_key == key)
    )
    if existing is not None:
        return existing

    row = OutboxEvent(
        id=str(event.get("id") or uuid.uuid4()),
        event_type=str(event["event_type"]),
        aggregate_type=str(event["aggregate_type"]),
        aggregate_id=str(event["aggregate_id"]),
        payload=str(event.get("payload", "{}")),
        idempotency_key=key,
        created_at=event.get("created_at") or datetime.now(timezone.utc),
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError:
        return session.scalar(
            select(OutboxEvent).where(OutboxEvent.idempotency_key == key)
        )
    return row
