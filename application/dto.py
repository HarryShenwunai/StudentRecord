"""Lean, presentation-neutral data transfer objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class AssessmentCreateDTO:
    title: str
    items: list[dict[str, Any]]
    curriculum_version_id: str
    teacher_id: str


@dataclass(frozen=True)
class TeacherEvidenceRow:
    response_id: str
    knowledge_point_id: str
    normalized_score: float
    total_weight: float
    submitted_at: datetime
    verification_status: str


@dataclass(frozen=True)
class ParentEvidenceRow:
    knowledge_point_id: str
    normalized_score: float
    submitted_at: datetime
    verification_status: str


@dataclass(frozen=True)
class ParentReportDTO:
    student_id: str
    knowledge_point_id: str
    status: str
    mastery_mean: float | None
    evidence: list[ParentEvidenceRow] = field(default_factory=list)


@dataclass(frozen=True)
class MasterySnapshotDTO:
    student_id: str
    knowledge_point_id: str
    status: str
    mastery_mean: float
    credible_interval_lower: float
    credible_interval_upper: float
