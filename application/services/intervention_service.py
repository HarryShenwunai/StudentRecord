"""Non-causal intervention plan and follow-up commands."""

from __future__ import annotations

from typing import Any

from application.errors import NotFoundError, ValidationError


def _factory(target):
    return getattr(target, "uow_factory", target)


class InterventionCommandService:
    def __init__(self, target) -> None:
        self.target = target
        self.uow_factory = _factory(target)

    def create(self, *, student_id: str, plan: str, created_by: str,
               owner_id: str | None = None, due_date: str | None = None,
               diagnosis_id: str | None = None, ability_snapshot_id: str | None = None,
               teacher_note: str | None = None) -> dict[str, Any]:
        if not student_id or not plan.strip():
            raise ValidationError("student and plan are required")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            if uow.repositories.classic.get_student_option(student_id) is None:
                raise ValidationError("student not found")
            if diagnosis_id:
                diagnosis = uow.repositories.diagnosis.get_diagnosis(diagnosis_id)
                if diagnosis is None:
                    raise ValidationError("diagnosis not found")
                if diagnosis is not None and diagnosis.get("student_id") != student_id:
                    raise ValidationError("diagnosis belongs to another student")
            if ability_snapshot_id:
                snapshot = uow.repositories.ability.get_snapshot(ability_snapshot_id)
                if snapshot is None:
                    raise ValidationError("ability snapshot not found")
                if snapshot is not None and snapshot.get("student_id") != student_id:
                    raise ValidationError("ability snapshot belongs to another student")
            row = uow.repositories.interventions.add_intervention({
                "student_id": student_id, "plan": plan,
                "created_by": created_by, "owner_id": owner_id,
                "due_date": due_date, "diagnosis_id": diagnosis_id,
                "ability_snapshot_id": ability_snapshot_id,
                "teacher_note": teacher_note, "status": "PLANNED",
            })
            uow.repositories.audit.record(
                actor_id=created_by, action="INTERVENTION_CREATED",
                entity_type="intervention", entity_id=row["id"], after=row,
            )
            uow.commit()
            return row

    def update(self, intervention_id: str, *, actor_id: str, status: str | None = None,
               owner_id: str | None = None, due_date: str | None = None,
               teacher_note: str | None = None) -> dict[str, Any]:
        allowed = {"PLANNED", "ACTIVE", "PAUSED", "COMPLETED", "CANCELLED"}
        if status is not None and status not in allowed:
            raise ValidationError("invalid intervention status")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            current = uow.repositories.interventions.get_intervention(intervention_id)
            if current is None:
                raise NotFoundError("intervention not found")
            changes = {name: value for name, value in {
                "status": status, "owner_id": owner_id,
                "due_date": due_date, "teacher_note": teacher_note,
            }.items() if value is not None}
            result = uow.repositories.interventions.update_intervention(intervention_id, **changes)
            uow.repositories.audit.record(
                actor_id=actor_id, action="INTERVENTION_UPDATED",
                entity_type="intervention", entity_id=intervention_id,
                before=current, after=result,
            )
            uow.commit()
            return result

    def add_followup(self, intervention_id: str, *, actor_id: str,
                     scheduled_at: str | None = None, retest_response_id: str | None = None,
                     status: str = "PLANNED", qualitative_note: str | None = None) -> dict[str, Any]:
        if status not in {"PLANNED", "DUE", "COMPLETED", "MISSED"}:
            raise ValidationError("invalid follow-up status")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            intervention = uow.repositories.interventions.get_intervention(intervention_id)
            if intervention is None:
                raise NotFoundError("intervention not found")
            if retest_response_id:
                response_student = uow.repositories.assessment.response_student_id(retest_response_id)
                if response_student is None:
                    raise ValidationError("retest response not found")
                if response_student is not None and response_student != intervention.get("student_id"):
                    raise ValidationError("retest response belongs to another student")
            row = uow.repositories.interventions.add_followup({
                "intervention_id": intervention_id, "scheduled_at": scheduled_at,
                "retest_response_id": retest_response_id, "status": status,
                "qualitative_note": qualitative_note, "teacher_id": actor_id,
            })
            uow.repositories.audit.record(
                actor_id=actor_id, action="INTERVENTION_FOLLOWUP_CREATED",
                entity_type="followup", entity_id=row["id"], after=row,
            )
            uow.commit()
            return row

    def record_followup(self, followup_id: str, *, actor_id: str,
                        status: str | None = None, qualitative_note: str | None = None) -> dict[str, Any]:
        if status is not None and status not in {"PLANNED", "DUE", "COMPLETED", "MISSED"}:
            raise ValidationError("invalid follow-up status")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            current = uow.repositories.interventions.get_followup(followup_id)
            if current is None:
                raise NotFoundError("follow-up not found")
            # Follow-up rows are intentionally updated only through this
            # command; the qualitative note does not assert causality.
            changes = {name: value for name, value in {
                "status": status, "qualitative_note": qualitative_note,
            }.items() if value is not None}
            row = uow.repositories.interventions.update_followup(followup_id, **changes)
            uow.repositories.audit.record(
                actor_id=actor_id, action="INTERVENTION_FOLLOWUP_RECORDED",
                entity_type="followup", entity_id=followup_id,
                before=current, after=row,
            )
            uow.commit()
            return row


class InterventionQueryService:
    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def list(self, *, student_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            return uow.repositories.interventions.list_interventions(student_id=student_id, status=status)

    def detail(self, intervention_id: str) -> dict[str, Any] | None:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.interventions.get_intervention(intervention_id)
            if row is None:
                return None
            return {**row, "followups": uow.repositories.interventions.list_followups(intervention_id)}

    def student_options(self) -> list[dict[str, str]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.classic.list_student_options()
            uow.rollback()
            return rows
