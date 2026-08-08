from datetime import datetime, timezone

import pytest

from application.errors import ConflictError
from application.services.assessment_service import AssessmentService
from domain.assessment import DomainError
from infrastructure.persistence.memory_assessment_store import MemoryAssessmentStore


def _service_with_assessment():
    store = MemoryAssessmentStore()
    service = AssessmentService(store)
    assessment = service.create_assessment(
        "Quiz", [{"prompt": "2+2", "max_score": 1, "kp_mappings": [{"kp_id": "kp-1", "weight": 1}]}],
        "cv-1", "teacher-1",
    )
    return store, service, assessment


def test_create_assessment_with_item_mapping():
    store, _, assessment = _service_with_assessment()
    assert assessment["id"] in store.assessments
    assert len(assessment["item_ids"]) == 1


def test_mark_response_rejects_score_outside_bounds():
    _, service, assessment = _service_with_assessment()
    attempt = service.submit_attempt(assessment["id"], "student-1", datetime.now(timezone.utc), "INDEPENDENT")
    with pytest.raises(DomainError):
        service.mark_response(attempt["id"], assessment["item_ids"][0], 2, 1, "TEACHER_CONFIRMED", 0, [], "teacher-1")


def test_stale_response_version_returns_conflict_and_enqueues_outbox():
    store, service, assessment = _service_with_assessment()
    attempt = service.submit_attempt(assessment["id"], "student-1", datetime.now(timezone.utc), "INDEPENDENT")
    response = service.mark_response(attempt["id"], assessment["item_ids"][0], 1, 1, "TEACHER_CONFIRMED", 0, [], "teacher-1")
    assert response["outbox_event_id"] in store.outbox
    with pytest.raises(ConflictError):
        service.mark_response(attempt["id"], assessment["item_ids"][0], 0, 1, "TEACHER_CONFIRMED", 0, [], "teacher-1")
