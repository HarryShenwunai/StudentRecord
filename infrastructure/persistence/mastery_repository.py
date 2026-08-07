"""Focused persistence operations for mastery model runs and snapshots."""

from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import (
    MasteryEvidence, MasterySnapshot, ModelRun,
)


class MasteryRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_run_by_key(self, idempotency_key: str) -> Optional[ModelRun]:
        return self.session.scalar(
            select(ModelRun).where(ModelRun.idempotency_key == idempotency_key)
        )

    def add_run(self, run: ModelRun) -> ModelRun:
        self.session.add(run)
        return run

    def add_evidence(self, evidence: Iterable[MasteryEvidence]) -> None:
        self.session.add_all(list(evidence))

    def replace_snapshot(self, snapshot: MasterySnapshot) -> MasterySnapshot:
        existing = self.session.scalar(
            select(MasterySnapshot).where(
                MasterySnapshot.model_run_id == snapshot.model_run_id,
                MasterySnapshot.student_id == snapshot.student_id,
                MasterySnapshot.knowledge_point_id == snapshot.knowledge_point_id,
            )
        )
        if existing is None:
            self.session.add(snapshot)
            return snapshot
        for column in MasterySnapshot.__table__.columns:
            if column.name != "id":
                setattr(existing, column.name, getattr(snapshot, column.name))
        return existing
