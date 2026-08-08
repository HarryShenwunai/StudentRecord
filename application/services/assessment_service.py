"""Assessment write use cases backed by a repository port."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Protocol

from application.errors import ConflictError, NotFoundError
from domain.assessment.rules import validate_mapping_weights, validate_score


class AssessmentRepository(Protocol):
    def new_id(self, prefix: str) -> str: ...
    def save_assessment(self, row: dict[str, Any]) -> None: ...
    def save_item(self, row: dict[str, Any]) -> None: ...
    def save_attempt(self, row: dict[str, Any]) -> None: ...
    def save_response(self, row: dict[str, Any]) -> None: ...
    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None: ...
    def get_response_for_item(self, attempt_id: str, assessment_item_id: str) -> dict[str, Any] | None: ...
    def enqueue_outbox(self, row: dict[str, Any]) -> None: ...


class AssessmentService:
    def __init__(self, store: AssessmentRepository, uow=None) -> None:
        self.store = store
        self.uow = uow

    def create_assessment(self, title: str, items: list[dict[str, Any]], curriculum_version_id: str, teacher_id: str) -> dict[str, Any]:
        assessment = {
            "id": self.store.new_id("assessment"), "title": title, "curriculum_version_id": curriculum_version_id,
            "teacher_id": teacher_id, "created_at": _now(), "item_ids": [],
        }
        # Persist the aggregate root before its item rows.  This matters for
        # normalized SQL backends with foreign-key enforcement; dict test fakes
        # remain unaffected by the ordering.
        self.store.save_assessment(assessment)
        for sequence, raw_item in enumerate(items, start=1):
            validate_score(0, float(raw_item["max_score"]))
            mappings = raw_item.get("kp_mappings", [])
            validate_mapping_weights(mappings)
            item = {
                "id": self.store.new_id("assessment-item"), "assessment_id": assessment["id"],
                "sequence_number": sequence, "prompt": raw_item["prompt"],
                "maximum_score": float(raw_item["max_score"]), "kp_mappings": mappings,
            }
            self.store.save_item(item)
            assessment["item_ids"].append(item["id"])
        return assessment

    def submit_attempt(self, assessment_id: str, student_id: str, submitted_at: datetime, support_context: str) -> dict[str, Any]:
        if assessment_id not in getattr(self.store, "assessments", {}):
            raise NotFoundError("assessment not found")
        attempt = {
            "id": self.store.new_id("attempt"), "assessment_id": assessment_id, "student_id": student_id,
            "submitted_at": submitted_at, "support_context": support_context, "data_source": "LIVE",
        }
        self.store.save_attempt(attempt)
        return attempt

    def mark_response(
        self, attempt_id: str, assessment_item_id: str, score: float, maximum_score: float,
        verification_status: str, row_version: int, rubrics: list[dict[str, Any]] | None, actor_id: str,
    ) -> dict[str, Any]:
        validate_score(score, maximum_score)
        attempt = self.store.get_attempt(attempt_id)
        if attempt is None:
            raise NotFoundError("attempt not found")
        existing = self.store.get_response_for_item(attempt_id, assessment_item_id)
        if existing and existing["row_version"] != row_version:
            raise ConflictError(f"stale row_version; current is {existing['row_version']}")
        response = existing or {
            "id": self.store.new_id("response"), "attempt_id": attempt_id,
            "assessment_item_id": assessment_item_id, "row_version": 0,
        }
        response.update({
            "score": float(score), "maximum_score": float(maximum_score),
            "verification_status": verification_status, "rubrics": rubrics or [],
            "marked_by": actor_id, "submitted_at": attempt["submitted_at"],
            "support_context": attempt["support_context"], "data_source": attempt.get("data_source", "LIVE"),
        })
        response["row_version"] += 1
        self.store.save_response(response)
        event = {
            "id": self.store.new_id("outbox"), "event_type": "RESPONSE_CHANGED",
            "aggregate_type": "item_response", "aggregate_id": response["id"],
            "payload": {"student_id": attempt["student_id"], "response_id": response["id"]},
            "idempotency_key": f"response:{response['id']}:{response['row_version']}",
            "created_at": _now(), "processed_at": None, "attempt_count": 0,
            "lease_token": "", "lease_until": None,
        }
        self.store.enqueue_outbox(event)
        return {**response, "outbox_event_id": event["id"]}


def _now() -> datetime:
    return datetime.now(timezone.utc)
