"""Domain vocabulary and invariants for teacher-reviewed diagnoses."""

from __future__ import annotations

from enum import Enum


class DiagnosisType(str, Enum):
    MISCONCEPTION = "MISCONCEPTION"
    LEARNING_BEHAVIOUR = "LEARNING_BEHAVIOUR"
    PROCEDURAL_ERROR = "PROCEDURAL_ERROR"
    INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"


class DiagnosisStatus(str, Enum):
    PENDING_REVIEW = "PENDING_REVIEW"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"


def validate_diagnosis_fields(diagnosis_type: str, concept: str | None = None) -> None:
    if diagnosis_type not in {item.value for item in DiagnosisType}:
        raise ValueError("unsupported diagnosis type")
    if diagnosis_type == DiagnosisType.MISCONCEPTION and not (concept or "").strip():
        raise ValueError("MISCONCEPTION requires a specific concept")
