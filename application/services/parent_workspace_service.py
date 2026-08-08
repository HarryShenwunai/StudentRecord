"""Parent read model: evidence trail, safe status copy and linked scope."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Iterable

from application.dto import (
    ParentAbilityDTO,
    ParentDiagnosisDTO,
    ParentInterventionDTO,
    ParentRecentWorkDTO,
    ParentWorkspaceDTO,
    ParentWrongNotebookDTO,
)
from application.services.diagnosis_service import DiagnosisReviewQueryService
from application.services.intervention_service import InterventionQueryService
from application.services.capability_service import FeatureAvailabilityQueryService


def _factory(target):
    return getattr(target, "uow_factory", target)


class ParentWorkspaceQueryService:
    """Compose a server-side, whitelist-only view for one linked child.

    ``classic_data`` and ``backend`` are optional compatibility read ports for
    the legacy student/homework and wrong-notebook stores.  All v2 facts are
    queried through the shared UoW repositories.
    """

    def __init__(self, target, *, classic_data: Any | None = None, backend: Any | None = None) -> None:
        self.target = target
        self.uow_factory = _factory(target)
        self.classic_data = classic_data
        self.backend = backend
        self.diagnoses = DiagnosisReviewQueryService(target)
        self.interventions = InterventionQueryService(target)

    def get(self, student_id: str, *, scope_ids: Iterable[str] | None = None) -> ParentWorkspaceDTO:
        if scope_ids is not None and student_id not in set(scope_ids):
            raise PermissionError("student is outside parent scope")
        classic_student = self._classic_student(student_id)
        recent_work = self._recent_work(student_id)
        all_diagnoses = self.diagnoses.list(student_id=student_id)
        diagnoses = [
            ParentDiagnosisDTO(
                id=row["id"], student_id=row["student_id"],
                diagnosis_type=row["diagnosis_type"], concept=row.get("concept"),
            )
            for row in self.diagnoses.parent_projection(student_id)
            if row.get("status") == "CONFIRMED"
        ]
        interventions = [
            ParentInterventionDTO(
                id=row["id"], student_id=row["student_id"], plan=row["plan"],
                status=row["status"], due_date=row.get("due_date"),
                followups=[
                    {"id": item["id"], "scheduled_at": item.get("scheduled_at"), "status": item.get("status")}
                    for item in (self.interventions.detail(row["id"]) or {}).get("followups", [])
                ],
            )
            for row in self.interventions.list(student_id=student_id)
        ]
        snapshots, processing = self._evidence(student_id)
        ability = self._ability(student_id)
        wrong_notebook = self._wrong_notebook(student_id)
        waiting_confirmation = any(row.get("status") == "PENDING_REVIEW" for row in all_diagnoses)
        # Queue/worker state is authoritative while evidence is in flight or
        # failed.  A pending teacher review must not hide a retry/dead-letter
        # signal from the parent.  Only stable states may become
        # WAITING_TEACHER_CONFIRMATION.
        active_processing = processing.get("status") in {
            "QUEUED", "RUNNING", "FAILED_RETRYABLE", "DEAD_LETTER",
        }
        processing_status = (
            "WAITING_TEACHER_CONFIRMATION"
            if waiting_confirmation and not active_processing
            else processing["status"]
        )
        name = (classic_student.get("name") or "未命名学生") if classic_student else "未命名学生"
        return ParentWorkspaceDTO(
            student_id,
            student_name=name,
            recent_work=recent_work,
            processing_status=processing_status,
            processing_copy=("教师正在核对这条学习证据，确认后才会显示诊断。" if waiting_confirmation and not active_processing else processing.get("copy")),
            calculated_at=processing.get("calculated_at"),
            has_new_evidence_processing=bool(processing.get("has_new_evidence_processing")),
            mastering=[row for row in snapshots if row.get("status") in {"DEVELOPING", "SECURE", "PROFICIENT"}],
            needs_support=[row for row in snapshots if row.get("status") == "NEEDS_SUPPORT"],
            insufficient=[row for row in snapshots if row.get("status") == "INSUFFICIENT_EVIDENCE"],
            ability_profile=ability,
            diagnoses=diagnoses,
            wrong_notebook=wrong_notebook,
            interventions=interventions,
            suggestions=[],
        )

    def _classic_student(self, student_id: str) -> dict[str, Any] | None:
        for student in getattr(self.classic_data, "students", []) or []:
            if getattr(student, "id", None) == student_id:
                return {"id": student.id, "name": student.name, "grade": student.grade}
        # A restarted process may not have the legacy in-memory projection;
        # hydrate names through the same read repository instead of exposing a
        # student id as display text.
        try:
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                row = next((item for item in uow.repositories.classic.list_students() if item.id == student_id), None)
                uow.rollback()
            if row is not None:
                return {"id": row.id, "name": row.name, "grade": row.grade}
        except Exception:
            pass
        return None

    def _recent_work(self, student_id: str) -> list[ParentRecentWorkDTO]:
        rows = [row for row in (getattr(self.classic_data, "homeworks", []) or []) if getattr(row, "stu_id", None) == student_id]
        if not rows:
            try:
                with self.uow_factory() as uow:
                    assert uow.repositories is not None
                    rows = uow.repositories.classic.list_homework(stu_id=student_id)
                    uow.rollback()
            except Exception:
                rows = []
        rows.sort(key=lambda row: (getattr(row, "date", "") or "", getattr(row, "id", "")), reverse=True)
        return [ParentRecentWorkDTO(
            id=row.id, date=row.date, content=row.content, module_name=row.module_name,
            accuracy=float(row.accuracy), status="RECORDED",
        ) for row in rows[:8]]

    def _evidence(self, student_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        if self.backend is not None:
            state = FeatureAvailabilityQueryService(self.backend).get("assessment_mastery")
            if state.get("configured") and not state.get("available"):
                return [], {
                    "status": "NOT_STARTED",
                    "copy": "证据功能尚未启用，已保存的经典学习记录仍可查看。",
                    "calculated_at": None,
                    "has_new_evidence_processing": False,
                }
        snapshots: list[dict[str, Any]] = []
        processing_events: list[dict[str, Any]] = []
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            kp_names = {
                str(item.id): (getattr(item, "name", "") or "未命名知识点")
                for item in uow.repositories.classic.list_knowledge_points()
            }
            latest_by_kp: dict[str, dict[str, Any]] = {}
            for row in uow.repositories.mastery.list_snapshot_history(student_id=student_id):
                value = {
                    "knowledge_point_id": row.get("knowledge_point_id"),
                    "knowledge_point_name": self._knowledge_point_name(row.get("knowledge_point_id"), kp_names=kp_names),
                    "mastery_mean": row.get("mastery_mean"),
                    "status": row.get("status", "INSUFFICIENT_EVIDENCE"),
                    "calculated_at": row.get("calculated_at"),
                    "coverage": row.get("effective_evidence_weight"),
                }
                kp = str(value.get("knowledge_point_id") or "")
                old = latest_by_kp.get(kp)
                if old is None or str(value.get("calculated_at") or "") >= str(old.get("calculated_at") or ""):
                    latest_by_kp[kp] = value
            snapshots.extend(latest_by_kp.values())
            # The queue repository exposes only sanitized event mappings; a
            # payload is never included in this parent DTO.
            for event in uow.repositories.outbox.list_for_student(student_id):
                if event.get("status") not in {"DONE"}:
                    processing_events.append(event)
            uow.rollback()
        snapshots.sort(key=lambda row: str(row.get("calculated_at") or ""), reverse=True)
        latest = snapshots[0].get("calculated_at") if snapshots else None
        if processing_events:
            event = sorted(processing_events, key=lambda row: str(row.get("created_at") or ""), reverse=True)[0]
            status = str(event.get("status") or "QUEUED")
            if status not in {"QUEUED", "RUNNING", "FAILED_RETRYABLE", "DEAD_LETTER"}:
                status = "QUEUED"
            copies = {
                "QUEUED": "新证据正在处理，已保存的学习记录不会丢失",
                "RUNNING": "新证据正在处理，已保存的学习记录不会丢失",
                "FAILED_RETRYABLE": "处理暂时延迟，教师端已收到提醒",
                "DEAD_LETTER": "处理暂时延迟，教师端已收到提醒",
            }
            event_created = str(event.get("created_at") or "")
            latest_text = str(latest or "")
            return snapshots, {
                "status": status, "copy": copies[status], "calculated_at": latest,
                "has_new_evidence_processing": bool(latest and event_created > latest_text),
            }
        all_insufficient = bool(snapshots) and all(
            row.get("status") == "INSUFFICIENT_EVIDENCE" for row in snapshots
        )
        return snapshots, {
            "status": "INSUFFICIENT_EVIDENCE" if all_insufficient else ("READY" if snapshots else "NOT_STARTED"),
            "copy": "目前记录还不足以形成稳定判断，需要更多不同日期、不同题目记录" if all_insufficient else None,
            "calculated_at": latest,
            "has_new_evidence_processing": False,
        }

    def _knowledge_point_name(self, knowledge_point_id: Any, *, kp_names: dict[str, str] | None = None) -> str:
        if kp_names and str(knowledge_point_id) in kp_names:
            return kp_names[str(knowledge_point_id)] or "未命名知识点"
        for row in getattr(self.classic_data, "knowledge_points", []) or []:
            if getattr(row, "id", None) == knowledge_point_id:
                return getattr(row, "name", "") or "未命名知识点"
        return "未命名知识点"

    def _ability(self, student_id: str) -> list[ParentAbilityDTO]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.ability.list_snapshots(student_id=student_id)
            latest: dict[str, dict[str, Any]] = {}
            for row in rows:
                key = str(row.get("dimension_version_id") or "")
                old = latest.get(key)
                if old is None or str(row.get("calculated_at") or "") >= str(old.get("calculated_at") or ""):
                    latest[key] = row
            rows = list(latest.values())
            dimensions = {
                str(item.get("id")): item.get("name") or "未命名能力维度"
                for item in uow.repositories.ability.list_dimensions()
            }
            versions = {
                str(item.get("id")): item
                for item in uow.repositories.ability.list_dimension_versions()
            }
            uow.rollback()
        return [ParentAbilityDTO(
            dimension_version_id=row.get("dimension_version_id", ""),
            score=row.get("score"), interval_lower=row.get("interval_lower"),
            interval_upper=row.get("interval_upper"), coverage=row.get("coverage"),
            status=row.get("status", "INSUFFICIENT_EVIDENCE"),
            trend=row.get("trend"),
            dimension_name=dimensions.get(str(versions.get(str(row.get("dimension_version_id"), {})).get("dimension_id", "")), "")
            or "未命名能力维度",
        ) for row in rows]

    def _wrong_notebook(self, student_id: str) -> list[ParentWrongNotebookDTO]:
        # Parent projection reads only confirmed manual reviews through the
        # shared UoW.  Legacy worker rows and AI drafts never cross this port.
        try:
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                rows = uow.repositories.manual_reviews.confirmed_notebook(student_id)
                uow.rollback()
        except Exception:
            return []
        return [ParentWrongNotebookDTO(
            id=row.get("wrong_notebook_entry_id") or row["id"],
            student_id=row["student_id"], markdown=row.get("markdown") or "",
            created_at=row.get("reviewed_at") or row.get("created_at"),
        ) for row in rows if row.get("status") == "CONFIRMED" and row.get("markdown")]


# Stable alias for integration tests and route composition.
ParentWorkspaceService = ParentWorkspaceQueryService
