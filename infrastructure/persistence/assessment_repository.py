"""Focused session-backed CRUD for assessment write paths."""

from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import (
    Assessment, AssessmentItem, Attempt, ItemResponse,
)


class AssessmentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_assessment(self, assessment: Assessment) -> Assessment:
        self.session.add(assessment)
        return assessment

    def add_assessment_items(self, items: Iterable[AssessmentItem]) -> None:
        self.session.add_all(list(items))

    def get_assessment(self, assessment_id: str) -> Optional[Assessment]:
        return self.session.get(Assessment, assessment_id)

    def add_attempt(self, attempt: Attempt) -> Attempt:
        self.session.add(attempt)
        return attempt

    def upsert_response(self, response: ItemResponse) -> ItemResponse:
        existing = self.session.scalar(
            select(ItemResponse).where(
                ItemResponse.attempt_id == response.attempt_id,
                ItemResponse.assessment_item_id == response.assessment_item_id,
            )
        )
        if existing is None:
            self.session.add(response)
            return response
        for field in (
            "item_version_id", "score", "maximum_score", "verification_status",
            "evidence_granularity", "data_source", "scored_by", "scored_at", "note",
        ):
            setattr(existing, field, getattr(response, field))
        existing.row_version += 1
        return existing
