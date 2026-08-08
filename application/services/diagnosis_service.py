"""Teacher-reviewed diagnosis commands and safe read projections."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from application.errors import ConflictError, NotFoundError, ValidationError


def _factory(target):
    return getattr(target, "uow_factory", target)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DiagnosisReviewCommandService:
    """Write-side diagnosis workflow; every command owns one UoW."""

    def __init__(self, target) -> None:
        self.target = target
        self.uow_factory = _factory(target)

    def record_observation(self, row: dict[str, Any], *, actor_id: str | None = None) -> dict[str, Any]:
        value = dict(row)
        if not value.get("student_id"):
            raise ValidationError("student_id is required")
        value.setdefault("created_by", actor_id)
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            if uow.repositories.classic.get_student_option(str(value["student_id"])) is None:
                raise ValidationError("student not found")
            result = uow.repositories.diagnosis.add_observation(value)
            uow.repositories.audit.record(
                actor_id=actor_id, action="ERROR_OBSERVATION_CREATED",
                entity_type="error_observation", entity_id=result["id"], after=result,
            )
            uow.commit()
            return result

    def record_observation_with_pending_diagnosis(
        self,
        observation: dict[str, Any],
        diagnosis_type: str,
        *,
        concept: str | None = None,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a teacher observation and its review queue item atomically.

        This is the product-facing path for manual observations.  It does not
        invent AI output; any later AI suggestion is appended separately and
        remains ``PENDING_REVIEW``.
        """
        value = dict(observation)
        if not value.get("student_id"):
            raise ValidationError("student_id is required")
        _validate_fields(diagnosis_type, concept)
        value.setdefault("created_by", actor_id)
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            repo = uow.repositories.diagnosis
            if uow.repositories.classic.get_student_option(str(value["student_id"])) is None:
                raise ValidationError("student not found")
            observation_row = repo.add_observation(value)
            diagnosis_row = repo.add_diagnosis({
                "observation_id": observation_row["id"],
                "student_id": observation_row["student_id"],
                "diagnosis_type": diagnosis_type,
                "concept": concept,
                "status": "PENDING_REVIEW",
                "primary_key": True,
            })
            uow.repositories.audit.record(
                actor_id=actor_id, action="ERROR_OBSERVATION_CREATED",
                entity_type="error_observation", entity_id=observation_row["id"],
                after=observation_row,
            )
            uow.repositories.audit.record(
                actor_id=actor_id, action="DIAGNOSIS_CREATED",
                entity_type="error_diagnosis", entity_id=diagnosis_row["id"],
                after=diagnosis_row,
            )
            uow.commit()
            return {"observation": observation_row, "diagnosis": diagnosis_row}

    def save_ai_output(self, observation_id: str, raw_text: str, *, actor_id: str | None = None,
                       raw_json: str | None = None, model_name: str | None = None,
                       model_version: str | None = None, confidence: float | None = None) -> dict[str, Any]:
        if not raw_text:
            raise ValidationError("AI output text is required")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            if uow.repositories.diagnosis.get_observation(observation_id) is None:
                raise NotFoundError("observation not found")
            result = uow.repositories.diagnosis.add_ai_output({
                "observation_id": observation_id, "raw_text": raw_text,
                "raw_json": raw_json, "model_name": model_name,
                "model_version": model_version, "confidence": confidence,
                # AI can never self-confirm a diagnosis.
                "status": "PENDING_REVIEW", "created_by": actor_id,
            })
            uow.repositories.audit.record(
                actor_id=actor_id, action="AI_OUTPUT_RECORDED",
                entity_type="ai_output", entity_id=result["id"], after={"status": "PENDING_REVIEW"},
            )
            uow.commit()
            return result

    def create_pending_diagnosis(self, observation_id: str, diagnosis_type: str, *,
                                 concept: str | None = None, ai_output_id: str | None = None,
                                 actor_id: str | None = None) -> dict[str, Any]:
        _validate_fields(diagnosis_type, concept)
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            observation = uow.repositories.diagnosis.get_observation(observation_id)
            if observation is None:
                raise NotFoundError("observation not found")
            if uow.repositories.diagnosis.has_primary_for_observation(observation_id):
                raise ConflictError("observation already has a primary diagnosis")
            if ai_output_id:
                ai_output = uow.repositories.diagnosis.get_ai_output(ai_output_id)
                if ai_output is None:
                    raise NotFoundError("AI output not found")
                if ai_output.get("observation_id") != observation_id:
                    raise ValidationError("AI output does not belong to observation")
            result = uow.repositories.diagnosis.add_diagnosis({
                "observation_id": observation_id,
                "student_id": observation["student_id"],
                "diagnosis_type": diagnosis_type,
                "concept": concept,
                "status": "PENDING_REVIEW",
                "primary_key": True,
                "ai_output_id": ai_output_id,
            })
            uow.repositories.audit.record(
                actor_id=actor_id, action="DIAGNOSIS_CREATED",
                entity_type="error_diagnosis", entity_id=result["id"], after=result,
            )
            uow.commit()
            return result

    def confirm(self, diagnosis_id: str, *, actor_id: str, diagnosis_type: str | None = None,
                concept: str | None = None, rationale: str | None = None,
                request_id: str | None = None) -> dict[str, Any]:
        return self._review(
            diagnosis_id, status="CONFIRMED", actor_id=actor_id,
            diagnosis_type=diagnosis_type, concept=concept, rationale=rationale,
            request_id=request_id,
        )

    def modify(self, diagnosis_id: str, *, actor_id: str, diagnosis_type: str,
               concept: str | None = None, rationale: str | None = None,
               request_id: str | None = None) -> dict[str, Any]:
        return self._review(
            diagnosis_id, status="CONFIRMED", actor_id=actor_id,
            diagnosis_type=diagnosis_type, concept=concept, rationale=rationale,
            request_id=request_id,
        )

    def reject(self, diagnosis_id: str, *, actor_id: str, rationale: str | None = None,
               request_id: str | None = None) -> dict[str, Any]:
        return self._review(
            diagnosis_id, status="REJECTED", actor_id=actor_id,
            rationale=rationale, request_id=request_id,
        )

    def _review(self, diagnosis_id: str, *, status: str, actor_id: str,
                diagnosis_type: str | None = None, concept: str | None = None,
                rationale: str | None = None, request_id: str | None = None) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            repo = uow.repositories.diagnosis
            current = repo.get_diagnosis(diagnosis_id)
            if current is None:
                raise NotFoundError("diagnosis not found")
            dtype = diagnosis_type or current["diagnosis_type"]
            concept_value = concept if diagnosis_type is not None or concept is not None else current.get("concept")
            _validate_fields(dtype, concept_value)
            if status == "CONFIRMED":
                if repo.has_primary_for_observation(current["observation_id"], exclude_id=diagnosis_id):
                    raise ConflictError("observation already has a primary diagnosis")
                if dtype == "LEARNING_BEHAVIOUR":
                    dates = repo.distinct_observation_dates(current["student_id"])
                    if dates < 3:
                        raise ValidationError("learning behaviour confirmation requires 3 observation dates")
            before = dict(current)
            revision_no = repo.next_revision_no(diagnosis_id)
            lineage_id = (repo.list_revisions(diagnosis_id) or [{"lineage_id": diagnosis_id}])[0]["lineage_id"]
            revision = repo.add_revision({
                "diagnosis_id": diagnosis_id, "revision_no": revision_no,
                "lineage_id": lineage_id, "diagnosis_type": dtype,
                "concept": concept_value, "status": status,
                "rationale": rationale, "actor_id": actor_id,
            })
            updated = repo.update_diagnosis(
                diagnosis_id, diagnosis_type=dtype, concept=concept_value,
                status=status, current_revision_id=revision["id"],
            )
            uow.repositories.audit.record(
                actor_id=actor_id, action=f"DIAGNOSIS_{status}",
                entity_type="error_diagnosis", entity_id=diagnosis_id,
                before=before, after=updated, request_id=request_id,
            )
            uow.commit()
            return {**updated, "revision": revision}


class DiagnosisReviewQueryService:
    """Read-side diagnosis and parent-safe projections."""

    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def list(self, *, student_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            return uow.repositories.diagnosis.list_diagnoses(student_id=student_id, status=status)

    def detail(self, diagnosis_id: str) -> dict[str, Any] | None:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            diagnosis = uow.repositories.diagnosis.get_diagnosis(diagnosis_id)
            if diagnosis is None:
                return None
            return {**diagnosis, "revisions": uow.repositories.diagnosis.list_revisions(diagnosis_id)}

    def student_options(self) -> list[dict[str, str]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.classic.list_student_options()
            uow.rollback()
            return rows

    def parent_projection(self, student_id: str) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            # Deliberately whitelist fields; AI raw text/confidence and
            # review lineage never cross the parent boundary.
            return [
                {
                    "id": row["id"], "student_id": row["student_id"],
                    "diagnosis_type": row["diagnosis_type"], "concept": row.get("concept"),
                    "status": "CONFIRMED",
                }
                for row in uow.repositories.diagnosis.confirmed_for_parent(student_id)
            ]


def _validate_fields(diagnosis_type: str, concept: str | None) -> None:
    allowed = {"MISCONCEPTION", "LEARNING_BEHAVIOUR", "PROCEDURAL_ERROR", "INCOMPLETE_EVIDENCE"}
    if diagnosis_type not in allowed:
        raise ValidationError("unsupported diagnosis type")
    if diagnosis_type == "MISCONCEPTION" and not (concept or "").strip():
        raise ValidationError("MISCONCEPTION requires a specific concept")
