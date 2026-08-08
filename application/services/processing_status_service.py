"""Read-only processing status projection for teacher pages and polling."""

from __future__ import annotations

from typing import Any

from application.dto import ProcessingStatusDTO
from application.errors import ReadModelUnavailableError
from application.services.worker_services import sanitize_error


_STATUS_COPY = {
    "NOT_STARTED": "尚未开始证据处理",
    "QUEUED": "已保存，证据已排队处理",
    "RUNNING": "已保存，证据正在处理",
    "READY": "证据已准备好",
    "INSUFFICIENT_EVIDENCE": "目前记录还不足以形成稳定判断",
    "WAITING_TEACHER_CONFIRMATION": "等待教师核对",
    "FAILED_RETRYABLE": "处理暂时延迟，教师端已收到提醒",
    "DEAD_LETTER": "处理暂时延迟，教师端已收到提醒",
}


class ProcessingStatusQueryService:
    def __init__(self, store: Any) -> None:
        self.store = store

    def get(self, student_id: str, knowledge_point_id: str) -> ProcessingStatusDTO:
        snapshot, events, worker_last_active, facts = self._fresh_state(student_id, knowledge_point_id)
        if facts is None:
            snapshot = self.store.mastery_snapshots.get((student_id, knowledge_point_id))
            events = []
            facts = {
                "responses": self.store.responses,
                "assessment_items": self.store.assessment_items,
                "attempts": self.store.attempts,
            }
            raw_events = self.store.outbox.values()
        else:
            raw_events = events
        normalized_events = []
        for event in raw_events:
            payload = event.get("payload") or {}
            if isinstance(payload, str):
                import json
                try:
                    payload = json.loads(payload)
                except ValueError:
                    payload = {}
            if not payload and event.get("response_id"):
                payload = {"student_id": event.get("student_id"), "response_id": event.get("response_id")}
            if payload.get("student_id") != student_id or event.get("processed_at") is not None or event.get("status") == "DONE":
                continue
            response = facts["responses"].get(payload.get("response_id"))
            if response is None:
                continue
            item = facts["assessment_items"].get(response.get("assessment_item_id"), {})
            if any(str(mapping.get("kp_id")) == str(knowledge_point_id) for mapping in item.get("kp_mappings", [])):
                normalized_events.append({**event, "payload": payload})
        events = normalized_events
        if not snapshot and not events:
            return ProcessingStatusDTO("NOT_STARTED", worker_last_active=worker_last_active)
        if events:
            event = max(events, key=lambda row: row.get("created_at") or "")
            state = str(event.get("status") or ("RUNNING" if event.get("lease_token") else "QUEUED"))
            if state not in {"RUNNING", "QUEUED", "FAILED_RETRYABLE", "DEAD_LETTER"}:
                state = "QUEUED"
            return ProcessingStatusDTO(
                state,
                calculated_at=snapshot.get("calculated_at") if snapshot else None,
                has_new_evidence_processing=snapshot is not None,
                failure_summary=sanitize_error(event.get("last_error")) if state in {"FAILED_RETRYABLE", "DEAD_LETTER"} and event.get("last_error") else None,
                enqueued_at=event.get("enqueued_at") or event.get("created_at"),
                worker_last_active=worker_last_active,
            )
        state = str(snapshot.get("status") or "READY")
        if state not in {"INSUFFICIENT_EVIDENCE", "WAITING_TEACHER_CONFIRMATION"}:
            state = "READY"
        return ProcessingStatusDTO(state, calculated_at=snapshot.get("calculated_at"), worker_last_active=worker_last_active)

    def _fresh_state(self, student_id: str, knowledge_point_id: str):
        """Read persisted facts for every request when a UoW-backed store exists."""
        factory = getattr(self.store, "uow_factory", None)
        if not callable(factory):
            return None, None, None, None
        try:
            with factory() as uow:
                assert uow.repositories is not None
                facts = uow.repositories.mastery.load_facts()
                history = uow.repositories.mastery.list_snapshot_history(
                    student_id=student_id, knowledge_point_id=knowledge_point_id,
                )
                snapshot = max(history, key=lambda row: (row.get("calculated_at") or "", row.get("id") or ""), default=None)
                events = list(uow.repositories.outbox.list_for_student(student_id))
                worker_last_active = uow.repositories.worker_heartbeats.latest_seen("mastery")
                uow.rollback()
                return snapshot, events, worker_last_active, facts
        except ReadModelUnavailableError:
            raise
        except Exception as exc:
            raise ReadModelUnavailableError("evidence processing status is temporarily unavailable") from exc

    def for_attempt(self, attempt_id: str) -> list[dict[str, Any]]:
        factory = getattr(self.store, "uow_factory", None)
        if callable(factory):
            try:
                with factory() as uow:
                    assert uow.repositories is not None
                    facts = uow.repositories.mastery.load_facts()
                    attempt = facts["attempts"].get(attempt_id)
                    responses = facts["responses"]
                    items = facts["assessment_items"]
                    uow.rollback()
            except ReadModelUnavailableError:
                raise
            except Exception as exc:
                raise ReadModelUnavailableError("evidence processing status is temporarily unavailable") from exc
        else:
            attempt = self.store.attempts.get(attempt_id)
            responses = self.store.responses
            items = self.store.assessment_items
        if attempt is None:
            return []
        kps: set[str] = set()
        for response in responses.values():
            if response.get("attempt_id") != attempt_id:
                continue
            item = items.get(response.get("assessment_item_id"), {})
            kps.update(str(mapping.get("kp_id")) for mapping in item.get("kp_mappings", []))
        result = []
        for kp in sorted(kps):
            dto = self.get(str(attempt["student_id"]), kp)
            result.append({
                "knowledge_point_id": kp,
                **dto.to_dict(),
                "state_copy": _STATUS_COPY.get(dto.state, "证据处理状态未知"),
            })
        return result


def status_copy(state: str) -> str:
    """Sanitized user-facing processing copy for SSR and polling clients."""
    return _STATUS_COPY.get(state, "证据处理状态未知")
