"""Atomic assessment write commands.

The older :class:`AssessmentService` remains a compatibility API for domain
tests and non-SQL fakes.  Production web wiring uses this module so a teacher
save has one transaction spanning normalized facts, rubric scores, audit and
outbox rows.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from copy import deepcopy
from typing import Any, Iterable, Mapping

from application.dto import WriteReceipt
from application.errors import ConflictError, NotFoundError, ValidationError
from application.services.assessment_service import AssessmentService
from domain.assessment.rules import validate_mapping_weights, validate_score


class AssessmentCommandService:
    """Command facade owned by the application layer."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def create_assessment(
        self,
        title: str,
        items: list[dict[str, Any]],
        curriculum_version_id: str,
        teacher_id: str,
    ) -> dict[str, Any]:
        if not hasattr(self.store, "transaction"):
            return AssessmentService(self.store).create_assessment(
                title, items, curriculum_version_id, teacher_id
            )
        with self.store.transaction() as tx:
            assessment = {
                "id": tx.new_id("assessment"),
                "title": title,
                "curriculum_version_id": curriculum_version_id,
                "teacher_id": teacher_id,
                "created_at": _now(),
                "item_ids": [],
            }
            if not tx.uow.repositories.assessment.curriculum_exists(curriculum_version_id):
                raise ValidationError("curriculum version not found")
            tx.save_assessment(assessment)
            for sequence, raw in enumerate(items, start=1):
                maximum = _number(raw.get("max_score", raw.get("maximum_score")))
                validate_score(Decimal("0"), maximum)
                # Normalize numeric input once at the application boundary;
                # repositories receive Decimal values and never round scores
                # through binary floats.
                mappings = [
                    {
                        **mapping,
                        "weight": _number(mapping.get("weight")),
                    }
                    for mapping in (raw.get("kp_mappings") or [])
                ]
                validate_mapping_weights(mappings)
                for mapping in mappings:
                    if tx.uow.repositories.classic.get_knowledge_point_option(str(mapping.get("kp_id") or "")) is None:
                        raise ValidationError("knowledge point not found")
                item = {
                    "id": tx.new_id("assessment-item"),
                    "assessment_id": assessment["id"],
                    "sequence_number": sequence,
                    "prompt": str(raw.get("prompt", "")),
                    "maximum_score": maximum,
                    "kp_mappings": mappings,
                }
                tx.save_item(item)
                assessment["item_ids"].append(item["id"])
            # Keep the aggregate's item index in the compatibility payload.
            tx.save_assessment(assessment)
            tx.add_audit(
                actor_id=teacher_id,
                action="ASSESSMENT_CREATED",
                entity_type="assessment",
                entity_id=assessment["id"],
                after=assessment,
            )
            tx.commit()
            return assessment

    def submit_attempt(
        self,
        assessment_id: str,
        student_id: str,
        submitted_at: datetime,
        support_context: str,
        *,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        if not hasattr(self.store, "transaction"):
            return AssessmentService(self.store).submit_attempt(
                assessment_id, student_id, submitted_at, support_context
            )
        with self.store.transaction() as tx:
            if tx.get_assessment(assessment_id) is None:
                raise NotFoundError("assessment not found")
            if tx.uow.repositories.classic.get_student_option(student_id) is None:
                raise ValidationError("student not found")
            attempt = {
                "id": tx.new_id("attempt"),
                "assessment_id": assessment_id,
                "student_id": student_id,
                "submitted_at": submitted_at,
                "support_context": support_context,
                "data_source": "LIVE",
            }
            tx.save_attempt(attempt)
            tx.add_audit(
                actor_id=actor_id,
                action="ATTEMPT_CREATED",
                entity_type="attempt",
                entity_id=attempt["id"],
                after=attempt,
            )
            tx.commit()
            return attempt

    def score_attempt(
        self,
        attempt_id: str,
        responses: Iterable[Mapping[str, Any]],
        *,
        actor_id: str,
        assessment_id: str | None = None,
        request_id: str | None = None,
    ) -> WriteReceipt:
        """Save all supplied scores in one transaction and enqueue evidence."""
        if not hasattr(self.store, "transaction"):
            return self._score_compat(attempt_id, responses, actor_id=actor_id)
        saved_ids: list[str] = []
        event_ids: list[str] = []
        saved_at = _now()
        with self.store.transaction() as tx:
            attempt = tx.get_attempt(attempt_id)
            if attempt is None:
                raise NotFoundError("attempt not found")
            if assessment_id is not None and attempt.get("assessment_id") != assessment_id:
                raise NotFoundError("attempt not found")
            for raw in responses:
                item_id = str(raw.get("assessment_item_id") or raw.get("item_id") or "")
                item = tx.get_assessment_item(item_id)
                if item is None or item.get("assessment_id") != attempt.get("assessment_id"):
                    raise NotFoundError("assessment item not found")
                maximum = _number(item.get("maximum_score", raw.get("maximum_score")))
                score = _number(raw.get("score"))
                validate_score(score, maximum)
                existing = tx.get_response_for_item(attempt_id, item_id)
                expected = int(raw.get("row_version", existing.get("row_version", 0) if existing else 0))
                if existing is not None and int(existing.get("row_version", 0)) != expected:
                    raise ConflictError(
                        f"stale row_version; current is {existing.get('row_version')}"
                    )
                before = deepcopy(existing) if existing is not None else None
                response = deepcopy(existing) if existing is not None else {
                    "id": tx.new_id("response"),
                    "attempt_id": attempt_id,
                    "assessment_item_id": item_id,
                    "row_version": 0,
                }
                rubrics = []
                for rubric in (raw.get("rubrics") or []):
                    rubric_value = dict(rubric)
                    rubric_score = _number(rubric_value.get("score", 0))
                    rubric_max = _number(rubric_value.get("maximum_score", rubric_value.get("max_score", 1)))
                    if rubric_max <= 0 or rubric_score < 0 or rubric_score > rubric_max:
                        raise ValidationError("rubric score is outside its maximum")
                    rubric_value["score"] = rubric_score
                    rubric_value["maximum_score"] = rubric_max
                    rubrics.append(rubric_value)
                response.update({
                    "score": score,
                    "maximum_score": maximum,
                    "verification_status": str(raw.get("verification_status") or "TEACHER_CONFIRMED"),
                    "rubrics": rubrics,
                    "marked_by": actor_id,
                    "submitted_at": attempt.get("submitted_at"),
                    "support_context": attempt.get("support_context", "UNKNOWN"),
                    "data_source": attempt.get("data_source", "LIVE"),
                })
                response["row_version"] = int(response.get("row_version", 0)) + 1
                tx.save_response(response, expected_row_version=(expected if existing is not None else None))
                saved_ids.append(str(response["id"]))
                event = tx.enqueue_outbox({
                    "id": tx.new_id("outbox"),
                    "event_type": "RESPONSE_CHANGED",
                    "aggregate_type": "item_response",
                    "aggregate_id": response["id"],
                    "payload": {
                        "student_id": attempt["student_id"],
                        "response_id": response["id"],
                    },
                    "idempotency_key": f"response:{response['id']}:{response['row_version']}",
                    "created_at": saved_at,
                    "processed_at": None,
                    "attempt_count": 0,
                    "lease_token": "",
                    "lease_until": None,
                })
                event_ids.append(str(event["id"]))
                tx.add_audit(
                    actor_id=actor_id,
                    action="RESPONSE_SCORED",
                    entity_type="item_response",
                    entity_id=str(response["id"]),
                    before=before,
                    after=response,
                    request_id=request_id,
                )
            tx.commit()
        return WriteReceipt(tuple(saved_ids), tuple(event_ids), saved_at, "QUEUED")

    def _score_compat(
        self, attempt_id: str, responses: Iterable[Mapping[str, Any]], *, actor_id: str
    ) -> WriteReceipt:
        svc = AssessmentService(self.store)
        response_ids: list[str] = []
        event_ids: list[str] = []
        for raw in responses:
            result = svc.mark_response(
                attempt_id,
                str(raw.get("assessment_item_id") or raw.get("item_id")),
                float(raw["score"]),
                float(raw["maximum_score"]),
                str(raw.get("verification_status") or "TEACHER_CONFIRMED"),
                int(raw.get("row_version", 0)),
                list(raw.get("rubrics") or []),
                actor_id,
            )
            response_ids.append(result["id"])
            event_ids.append(result["outbox_event_id"])
        return WriteReceipt(tuple(response_ids), tuple(event_ids), _now(), "QUEUED")


def _number(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValidationError("score must be a finite number") from exc
    if not result.is_finite():
        raise ValidationError("score must be a finite number")
    return result


def _now() -> datetime:
    return datetime.now(timezone.utc)


# Name used by integrations that call this boundary a write command service.
AssessmentWriteCommandService = AssessmentCommandService
