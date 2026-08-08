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
class WriteReceipt:
    """Receipt for one atomic assessment write command.

    ``processing_state`` describes the asynchronous evidence pipeline only;
    it is deliberately never a claim that a mastery report is ready.
    """

    response_ids: tuple[str, ...] = ()
    outbox_event_ids: tuple[str, ...] = ()
    saved_at: datetime | None = None
    processing_state: str = "QUEUED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "response_ids": list(self.response_ids),
            "outbox_event_ids": list(self.outbox_event_ids),
            "saved_at": self.saved_at,
            "processing_state": self.processing_state,
        }


PROCESSING_STATES = (
    "NOT_STARTED", "QUEUED", "RUNNING", "READY",
    "INSUFFICIENT_EVIDENCE", "WAITING_TEACHER_CONFIRMATION",
    "FAILED_RETRYABLE", "DEAD_LETTER",
)


@dataclass(frozen=True)
class ProcessingStatusDTO:
    state: str
    calculated_at: datetime | None = None
    has_new_evidence_processing: bool = False
    failure_summary: str | None = None
    enqueued_at: datetime | None = None
    worker_last_active: datetime | None = None

    def __post_init__(self) -> None:
        if self.state not in PROCESSING_STATES:
            raise ValueError(f"unknown processing state: {self.state}")

    @property
    def status(self) -> str:
        return self.state

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "processing_state": self.state,
            "calculated_at": self.calculated_at,
            "has_new_evidence_processing": self.has_new_evidence_processing,
            "failure_summary": self.failure_summary,
            "enqueued_at": self.enqueued_at,
            "worker_last_active": self.worker_last_active,
        }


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
class ParentDiagnosisDTO:
    """Safe parent diagnosis projection; never contains AI or review fields."""

    id: str
    student_id: str
    diagnosis_type: str
    concept: str | None
    status: str = "CONFIRMED"


@dataclass(frozen=True)
class ParentRecentWorkDTO:
    id: str
    date: str
    content: str
    module_name: str
    accuracy: float
    status: str = "RECORDED"


@dataclass(frozen=True)
class ParentAbilityDTO:
    dimension_version_id: str
    score: float | None
    interval_lower: float | None
    interval_upper: float | None
    coverage: float | None
    status: str
    trend: float | None = None
    dimension_name: str = ""


@dataclass(frozen=True)
class ParentWrongNotebookDTO:
    id: str
    student_id: str
    markdown: str
    created_at: str | None = None


@dataclass(frozen=True)
class ParentInterventionDTO:
    id: str
    student_id: str
    plan: str
    status: str
    due_date: str | None = None
    followups: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class ParentWorkspaceDTO:
    student_id: str
    student_name: str = ""
    recent_work: list[ParentRecentWorkDTO] = field(default_factory=list)
    processing_copy: str | None = None
    calculated_at: Any | None = None
    has_new_evidence_processing: bool = False
    mastering: list[dict[str, Any]] = field(default_factory=list)
    needs_support: list[dict[str, Any]] = field(default_factory=list)
    insufficient: list[dict[str, Any]] = field(default_factory=list)
    ability_profile: list[ParentAbilityDTO] = field(default_factory=list)
    diagnoses: list[ParentDiagnosisDTO] = field(default_factory=list)
    wrong_notebook: list[ParentWrongNotebookDTO] = field(default_factory=list)
    interventions: list[ParentInterventionDTO] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    processing_status: str = "NOT_STARTED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "student_id": self.student_id,
            "student_name": self.student_name,
            "recent_work": [asdict(row) for row in self.recent_work],
            "processing_status": self.processing_status,
            "processing_copy": self.processing_copy,
            "calculated_at": self.calculated_at.isoformat() if hasattr(self.calculated_at, "isoformat") else self.calculated_at,
            "has_new_evidence_processing": self.has_new_evidence_processing,
            "mastering": list(self.mastering),
            "needs_support": list(self.needs_support),
            "insufficient": list(self.insufficient),
            "ability_profile": [asdict(row) for row in self.ability_profile],
            "diagnoses": [
                {
                    "id": row.id, "student_id": row.student_id,
                    "diagnosis_type": row.diagnosis_type, "concept": row.concept,
                    "status": row.status,
                }
                for row in self.diagnoses
            ],
            "interventions": [
                {
                    "id": row.id, "student_id": row.student_id, "plan": row.plan,
                    "status": row.status, "due_date": row.due_date,
                    "followups": list(row.followups),
                }
                for row in self.interventions
            ],
            "wrong_notebook": [asdict(row) for row in self.wrong_notebook],
            "suggestions": list(self.suggestions),
        }


@dataclass(frozen=True)
class MasterySnapshotDTO:
    student_id: str
    knowledge_point_id: str
    status: str
    mastery_mean: float
    credible_interval_lower: float
    credible_interval_upper: float
