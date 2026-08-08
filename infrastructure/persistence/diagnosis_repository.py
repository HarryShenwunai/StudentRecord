"""Repository for normalized diagnosis observations and review lineage."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from application.errors import ConflictError
from infrastructure.persistence.orm_models import (
    AIOutput,
    DiagnosisRevision,
    ErrorDiagnosis,
    ErrorObservation,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


class DiagnosisRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_observation(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("observation"))
        value.setdefault("created_at", _now())
        details = value.get("details_json")
        if details is not None and not isinstance(details, str):
            value["details_json"] = json.dumps(details, ensure_ascii=False, default=str)
        self.session.add(ErrorObservation(**{k: v for k, v in value.items() if k in _columns(ErrorObservation)}))
        self.session.flush()
        return value

    def get_observation(self, observation_id: str) -> dict[str, Any] | None:
        row = self.session.get(ErrorObservation, observation_id)
        return _observation_dict(row) if row else None

    def list_observations(self, *, student_id: str | None = None) -> list[dict[str, Any]]:
        stmt = select(ErrorObservation).order_by(ErrorObservation.observation_date.desc(), ErrorObservation.created_at.desc())
        if student_id is not None:
            stmt = stmt.where(ErrorObservation.student_id == student_id)
        return [_observation_dict(row) for row in self.session.scalars(stmt)]

    def add_ai_output(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("ai-output"))
        value["status"] = "PENDING_REVIEW"
        value.setdefault("created_at", _now())
        # AI output rows are append-only.  No update method is exposed.
        self.session.add(AIOutput(**{k: v for k, v in value.items() if k in _columns(AIOutput)}))
        self.session.flush()
        return value

    def get_ai_output(self, output_id: str) -> dict[str, Any] | None:
        row = self.session.get(AIOutput, output_id)
        return _ai_output_dict(row) if row else None

    def add_diagnosis(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("diagnosis"))
        value.setdefault("status", "PENDING_REVIEW")
        value.setdefault("primary_key", True)
        value.setdefault("created_at", _now())
        self.session.add(ErrorDiagnosis(**{k: v for k, v in value.items() if k in _columns(ErrorDiagnosis)}))
        try:
            self.session.flush()
        except IntegrityError as exc:
            # The partial unique index is the final race-safe guard for one
            # active primary diagnosis per observation.
            raise ConflictError("observation already has a primary diagnosis") from exc
        return value

    def get_diagnosis(self, diagnosis_id: str) -> dict[str, Any] | None:
        row = self.session.get(ErrorDiagnosis, diagnosis_id)
        return _diagnosis_dict(row) if row else None

    def list_diagnoses(self, *, student_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        stmt = select(ErrorDiagnosis).order_by(ErrorDiagnosis.created_at.desc())
        if student_id is not None:
            stmt = stmt.where(ErrorDiagnosis.student_id == student_id)
        if status is not None:
            stmt = stmt.where(ErrorDiagnosis.status == status)
        return [_diagnosis_dict(row) for row in self.session.scalars(stmt)]

    def update_diagnosis(self, diagnosis_id: str, **changes: Any) -> dict[str, Any]:
        row = self.session.get(ErrorDiagnosis, diagnosis_id)
        if row is None:
            raise KeyError(diagnosis_id)
        for name, value in changes.items():
            if name in _columns(ErrorDiagnosis) and name != "id":
                setattr(row, name, value)
        row.updated_at = _now()
        self.session.flush()
        return _diagnosis_dict(row)

    def add_revision(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("diagnosis-revision"))
        value.setdefault("created_at", _now())
        self.session.add(DiagnosisRevision(**{k: v for k, v in value.items() if k in _columns(DiagnosisRevision)}))
        self.session.flush()
        return value

    def list_revisions(self, diagnosis_id: str) -> list[dict[str, Any]]:
        stmt = select(DiagnosisRevision).where(DiagnosisRevision.diagnosis_id == diagnosis_id).order_by(DiagnosisRevision.revision_no)
        return [_revision_dict(row) for row in self.session.scalars(stmt)]

    def next_revision_no(self, diagnosis_id: str) -> int:
        value = self.session.scalar(select(func.max(DiagnosisRevision.revision_no)).where(DiagnosisRevision.diagnosis_id == diagnosis_id))
        return int(value or 0) + 1

    def has_primary_for_observation(self, observation_id: str, *, exclude_id: str | None = None) -> bool:
        stmt = select(ErrorDiagnosis.id).where(
            ErrorDiagnosis.observation_id == observation_id,
            ErrorDiagnosis.primary_key.is_(True),
            ErrorDiagnosis.status.not_in(("REJECTED", "ARCHIVED")),
        )
        if exclude_id:
            stmt = stmt.where(ErrorDiagnosis.id != exclude_id)
        return self.session.scalar(stmt) is not None

    def distinct_observation_dates(self, student_id: str) -> int:
        value = self.session.scalar(select(func.count(func.distinct(ErrorObservation.observation_date))).where(
            ErrorObservation.student_id == student_id,
            ErrorObservation.observation_date.is_not(None),
        ))
        return int(value or 0)

    def confirmed_for_parent(self, student_id: str) -> list[dict[str, Any]]:
        return self.list_diagnoses(student_id=student_id, status="CONFIRMED")


def _columns(cls) -> set[str]:
    return {column.name for column in cls.__table__.columns}


def _observation_dict(row: ErrorObservation) -> dict[str, Any]:
    value = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    if value.get("details_json"):
        try:
            value["details"] = json.loads(value["details_json"])
        except (TypeError, ValueError):
            value["details"] = {}
    return value


def _ai_output_dict(row: AIOutput) -> dict[str, Any]:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


def _diagnosis_dict(row: ErrorDiagnosis) -> dict[str, Any]:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


def _revision_dict(row: DiagnosisRevision) -> dict[str, Any]:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
