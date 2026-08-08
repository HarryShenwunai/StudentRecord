"""Repository for audit facts written inside an existing UoW."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid
from typing import Any, Mapping

from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import AuditEvent


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(
        self,
        *,
        actor_id: str | None,
        action: str,
        entity_type: str,
        entity_id: str,
        before: Any = None,
        after: Any = None,
        request_id: str | None = None,
        event_id: str | None = None,
    ) -> str:
        row = AuditEvent(
            id=event_id or f"audit-{uuid.uuid4().hex}",
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_json=_encode(before),
            after_json=_encode(after),
            request_id=request_id,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self.session.add(row)
        return row.id


def _encode(value: Any) -> str | None:
    return json.dumps(value, default=str, ensure_ascii=False) if value is not None else None

