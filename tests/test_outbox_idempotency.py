"""Unit coverage for transactional outbox idempotency."""

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")

from infrastructure.persistence.orm_models import Base
from infrastructure.persistence.outbox_repository import enqueue
from infrastructure.persistence.session import (
    create_engine_from_url,
    get_session_factory,
    session_scope,
)


def test_enqueue_deduplicates_an_idempotency_key() -> None:
    engine = create_engine_from_url("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = get_session_factory(engine)
    event = {
        "event_type": "RESPONSE_CHANGED",
        "aggregate_type": "item_response",
        "aggregate_id": "response-1",
        "payload": "{}",
        "idempotency_key": "response-1:v1",
    }
    with session_scope(factory) as session:
        first = enqueue(session, event)
        second = enqueue(session, event)
        assert first.id == second.id

    with session_scope(factory) as session:
        assert enqueue(session, event).id == first.id
