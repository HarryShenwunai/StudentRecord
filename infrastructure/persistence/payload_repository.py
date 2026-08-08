"""Repository for lossless application-service payload envelopes."""

from __future__ import annotations

import json
import uuid
from typing import Any, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import AssessmentPayload


class PayloadRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert(self, entity_type: str, entity_id: str, payload: Mapping[str, Any]) -> AssessmentPayload:
        row = self.session.scalar(
            select(AssessmentPayload).where(
                AssessmentPayload.entity_type == entity_type,
                AssessmentPayload.entity_id == entity_id,
            )
        )
        encoded = json.dumps(payload, default=_json_default, ensure_ascii=False)
        if row is None:
            row = AssessmentPayload(
                id=str(uuid.uuid4()),
                entity_type=entity_type,
                entity_id=entity_id,
                payload=encoded,
            )
            self.session.add(row)
        else:
            row.payload = encoded
        return row

    def all(self) -> list[AssessmentPayload]:
        return list(self.session.scalars(select(AssessmentPayload)))


def _json_default(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)
