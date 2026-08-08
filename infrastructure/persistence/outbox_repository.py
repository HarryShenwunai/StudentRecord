"""Transactional outbox operations with lease-based PostgreSQL claiming."""

from __future__ import annotations

import uuid
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from sqlalchemy import Connection, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import OutboxEvent


DEFAULT_MAX_ATTEMPTS = 5


class OutboxRepository:
    """Repository facade for transactional outbox operations.

    SQL/locking details remain in this module.  Application services receive
    this facade from ``SqlAlchemyUnitOfWork`` and never execute raw SQL.
    """

    def __init__(self, session: Session, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> None:
        self.session = session
        self.max_attempts = max_attempts

    def enqueue(self, event: Mapping[str, Any]) -> OutboxEvent:
        return enqueue(self.session, event)

    def get(self, event_id: str) -> OutboxEvent | None:
        return self.session.get(OutboxEvent, event_id)

    def retry_dead_letter(
        self,
        event_id: str,
        *,
        actor_id: str,
        request_id: str | None = None,
        audit=None,
    ) -> Mapping[str, Any] | None:
        """Create a fresh queued event; the dead-letter row is immutable."""
        source = self.get(event_id)
        if source is None or source.status != "DEAD_LETTER":
            return None
        lineage_id = source.lineage_id or source.id
        new_id = str(uuid.uuid4())
        retry_key = f"manual-retry:{source.id}:{new_id}"
        row = OutboxEvent(
            id=new_id, event_type=source.event_type,
            aggregate_type=source.aggregate_type, aggregate_id=source.aggregate_id,
            payload=source.payload, idempotency_key=retry_key,
            retry_of_event_id=source.id, lineage_id=lineage_id,
            created_at=datetime.now(timezone.utc), status="QUEUED",
            available_at=datetime.now(timezone.utc), attempts=0,
            attempt_count=0,
        )
        self.session.add(row)
        self.session.flush()
        if audit is not None:
            audit.record(
                actor_id=actor_id, action="OUTBOX_RETRY",
                entity_type="outbox_event", entity_id=row.id,
                before={"retry_of_event_id": source.id, "status": source.status},
                after={"id": row.id, "retry_of_event_id": source.id, "status": row.status, "lineage_id": lineage_id},
                request_id=request_id,
            )
        return _as_mapping(row)

    def retry_dead_letters(
        self,
        event_ids: Sequence[str],
        *,
        actor_id: str,
        request_id: str | None = None,
        audit=None,
    ) -> list[Mapping[str, Any]]:
        rows: list[Mapping[str, Any]] = []
        for event_id in event_ids:
            value = self.retry_dead_letter(
                str(event_id), actor_id=actor_id, request_id=request_id, audit=audit,
            )
            if value is not None:
                rows.append(value)
        return rows

    def lease_valid(self, event_id: str, worker_id: str, *, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        row = self.get(event_id)
        return bool(
            row is not None
            and row.processed_at is None
            and row.status == "RUNNING"
            and row.lease_token == worker_id
            and row.lease_until is not None
            and _as_utc(row.lease_until) > _as_utc(now)
        )

    def recover_expired(self, *, now: datetime | None = None, limit: int = 100) -> int:
        """Return expired leases to the queue without consuming an attempt."""
        now = now or datetime.now(timezone.utc)
        rows = list(self.session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.processed_at.is_(None),
                OutboxEvent.status == "RUNNING",
                OutboxEvent.lease_until.is_not(None),
                OutboxEvent.lease_until <= now,
            ).limit(limit)
        ))
        for row in rows:
            row.status = "FAILED_RETRYABLE"
            row.lease_token = None
            row.lease_until = None
            row.available_at = now
        return len(rows)

    def dashboard(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Return bounded, stack-trace-free queue health metrics."""
        now = now or datetime.now(timezone.utc)
        rows = list(self.session.scalars(select(OutboxEvent)))
        waiting = [
            row for row in rows
            if row.processed_at is None and row.status not in ("DONE", "DEAD_LETTER")
        ]
        queued = [row for row in waiting if row.status in ("QUEUED", "FAILED_RETRYABLE")]
        oldest = min((row.available_at or row.created_at for row in queued), default=None)
        retries = sum(int(row.attempts or row.attempt_count or 0) for row in rows if row.status == "FAILED_RETRYABLE")
        dead = [row for row in rows if row.status == "DEAD_LETTER"]
        return {
            "queue_count": len(queued),
            "running_count": sum(1 for row in waiting if row.status == "RUNNING"),
            "oldest_waiting_at": oldest,
            "oldest_wait_seconds": max(0.0, (_as_utc(now) - _as_utc(oldest)).total_seconds()) if oldest else 0.0,
            "retry_count": retries,
            "dead_letter_count": len(dead),
            "max_attempts": self.max_attempts,
            "dead_letters": [
                {
                    "id": row.id, "event_type": row.event_type,
                    "aggregate_type": row.aggregate_type, "attempts": row.attempts,
                    "last_error": (row.last_error or "")[:240],
                    "dead_lettered_at": row.dead_lettered_at,
                }
                for row in dead
            ],
        }

    def list_for_student(self, student_id: str) -> list[Mapping[str, Any]]:
        """Return sanitized queue rows associated with one student.

        Payload parsing stays repository-owned; callers receive lifecycle
        fields only and can never accidentally expose response details.
        """
        rows: list[Mapping[str, Any]] = []
        for row in self.session.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at.desc())):
            payload = row.payload
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except (TypeError, ValueError):
                    payload = {}
            if not isinstance(payload, dict) or str(payload.get("student_id")) != str(student_id):
                continue
            rows.append({
                "id": row.id, "status": row.status, "created_at": row.created_at,
                "enqueued_at": row.created_at, "response_id": payload.get("response_id"),
                "student_id": str(student_id),
                "available_at": row.available_at, "attempts": row.attempts,
                "last_error": (row.last_error or "")[:200] if row.status in {"FAILED_RETRYABLE", "DEAD_LETTER"} else None,
            })
        return rows

    def claim_batch(
        self, limit: int, worker_id: str, lease_seconds: int
    ) -> Sequence[Mapping[str, Any]]:
        # PostgreSQL keeps the production ``SKIP LOCKED`` path in the module
        # level function below.  SQLite (used by memory:// tests) has no
        # equivalent and uses the same repository-owned transaction with
        # deterministic row updates instead.
        if self.session.bind.dialect.name == "sqlite":
            now = datetime.now(timezone.utc)
            rows = list(
                self.session.scalars(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.processed_at.is_(None),
                        OutboxEvent.status.notin_(("DONE", "DEAD_LETTER")),
                        (OutboxEvent.available_at.is_(None) | (OutboxEvent.available_at <= now)),
                        OutboxEvent.attempts < self.max_attempts,
                        (OutboxEvent.lease_until.is_(None)
                         | (OutboxEvent.lease_until < now)),
                    )
                    .order_by(OutboxEvent.created_at, OutboxEvent.id)
                    .limit(limit)
                )
            )
            leased_until = now + timedelta(seconds=lease_seconds)
            result: list[Mapping[str, Any]] = []
            for row in rows:
                row.lease_token = worker_id
                row.lease_until = leased_until
                row.attempt_count += 1
                row.attempts = max(int(row.attempts or 0), int(row.attempt_count or 0))
                row.status = "RUNNING"
                result.append(_as_mapping(row))
            self.session.flush()
            return result
        return claim_batch(
            self.session.connection(), limit, worker_id, lease_seconds,
            max_attempts=self.max_attempts,
        )

    def mark_done(self, event_id: str, worker_id: str) -> bool:
        if self.session.bind.dialect.name == "sqlite":
            now = datetime.now(timezone.utc)
            row = self.session.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id))
            if row is None or row.processed_at is not None or row.lease_token != worker_id or not row.lease_until or _as_utc(row.lease_until) <= _as_utc(now):
                return False
            row.processed_at = datetime.now(timezone.utc)
            row.status = "DONE"
            row.available_at = None
            row.lease_token = None
            row.lease_until = None
            row.last_error = None
            return True
        return mark_done(self.session.connection(), event_id, worker_id)

    def mark_failed(
        self,
        event_id: str,
        worker_id: str,
        error: str,
        retry_seconds: int = 30,
    ) -> bool:
        if self.session.bind.dialect.name == "sqlite":
            now = datetime.now(timezone.utc)
            row = self.session.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id))
            if row is None or row.processed_at is not None or row.lease_token != worker_id or not row.lease_until or _as_utc(row.lease_until) <= _as_utc(now):
                return False
            row.last_error = error[:4000]
            row.status = "DEAD_LETTER" if int(row.attempts or row.attempt_count or 0) >= self.max_attempts else "FAILED_RETRYABLE"
            row.dead_lettered_at = datetime.now(timezone.utc) if row.status == "DEAD_LETTER" else None
            row.lease_token = None
            row.lease_until = None if row.status == "DEAD_LETTER" else datetime.now(timezone.utc) + timedelta(seconds=retry_seconds)
            row.available_at = None if row.status == "DEAD_LETTER" else row.lease_until
            return True
        return mark_failed(
            self.session.connection(), event_id, worker_id, error, retry_seconds,
            max_attempts=self.max_attempts,
        )


def _as_mapping(row: OutboxEvent) -> Mapping[str, Any]:
    """Return the stable mapping shape consumed by the application service."""
    return {
        "id": row.id,
        "event_type": row.event_type,
        "aggregate_type": row.aggregate_type,
        "aggregate_id": row.aggregate_id,
        "payload": row.payload,
        "idempotency_key": row.idempotency_key,
        "retry_of_event_id": row.retry_of_event_id,
        "lineage_id": row.lineage_id,
        "created_at": row.created_at,
        "processed_at": row.processed_at,
        "status": row.status,
        "available_at": row.available_at,
        "attempt_count": row.attempt_count,
        "attempts": row.attempts,
        "last_error": row.last_error,
        "lease_token": row.lease_token or "",
        "lease_until": row.lease_until,
        "dead_lettered_at": row.dead_lettered_at,
    }


def claim_batch(
    conn: Connection,
    limit: int,
    worker_id: str,
    lease_seconds: int,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> Sequence[Mapping[str, Any]]:
    """Lease unprocessed events atomically; PostgreSQL workers do not block."""
    statement = text(
        """
        WITH candidates AS (
            SELECT id
            FROM outbox_events
            WHERE processed_at IS NULL
              AND status NOT IN ('DONE', 'DEAD_LETTER')
              AND (available_at IS NULL OR available_at <= NOW())
              AND attempts < :max_attempts
              AND (lease_until IS NULL OR lease_until < NOW())
            ORDER BY created_at, id
            FOR UPDATE SKIP LOCKED
            LIMIT :limit
        )
        UPDATE outbox_events AS event
        SET lease_token = :worker_id,
            lease_until = NOW() + make_interval(secs => :lease_seconds),
            attempt_count = event.attempt_count + 1,
            attempts = GREATEST(event.attempts, event.attempt_count + 1),
            status = 'RUNNING'
        FROM candidates
        WHERE event.id = candidates.id
        RETURNING event.*
        """
    )
    return conn.execute(
        statement,
        {"limit": limit, "worker_id": worker_id, "lease_seconds": lease_seconds, "max_attempts": max_attempts},
    ).mappings().all()


def mark_done(conn: Connection, event_id: str, worker_id: str) -> bool:
    """Mark an event processed only when it remains owned by this worker."""
    result = conn.execute(
        text(
            """
            UPDATE outbox_events
            SET processed_at = NOW(), lease_token = NULL, lease_until = NULL,
                last_error = NULL, status = 'DONE', available_at = NULL
            WHERE id = :event_id AND processed_at IS NULL
              AND lease_token = :worker_id AND lease_until > NOW()
            """
        ),
        {"event_id": event_id, "worker_id": worker_id},
    )
    return result.rowcount == 1


def mark_failed(
    conn: Connection, event_id: str, worker_id: str, error: str, retry_seconds: int = 30,
    *, max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> bool:
    """Release a leased event for retry after a bounded delay."""
    result = conn.execute(
        text(
            """
            UPDATE outbox_events
            SET last_error = :error, lease_token = NULL,
                lease_until = CASE WHEN attempts >= :max_attempts THEN NULL
                                   ELSE NOW() + make_interval(secs => :retry_seconds) END,
                available_at = CASE WHEN attempts >= :max_attempts THEN NULL
                                    ELSE NOW() + make_interval(secs => :retry_seconds) END,
                status = CASE WHEN attempts >= :max_attempts THEN 'DEAD_LETTER'
                              ELSE 'FAILED_RETRYABLE' END,
                dead_lettered_at = CASE WHEN attempts >= :max_attempts THEN NOW() ELSE NULL END
            WHERE id = :event_id AND processed_at IS NULL
              AND lease_token = :worker_id AND lease_until > NOW()
            """
        ),
        {
            "event_id": event_id,
            "worker_id": worker_id,
            "error": error[:4000],
            "retry_seconds": retry_seconds,
            "max_attempts": max_attempts,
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
        retry_of_event_id=event.get("retry_of_event_id"),
        lineage_id=event.get("lineage_id"),
        created_at=event.get("created_at") or datetime.now(timezone.utc),
        status=str(event.get("status") or "QUEUED"),
        available_at=event.get("available_at") or datetime.now(timezone.utc),
        attempts=int(event.get("attempts", event.get("attempt_count", 0)) or 0),
        attempt_count=int(event.get("attempt_count", 0) or 0),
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


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
