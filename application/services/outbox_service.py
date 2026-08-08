"""Lease-based outbox orchestration for mastery rebuilds."""

from __future__ import annotations

from application.services.mastery_service import rebuild_student_knowledge


class OutboxService:
    def __init__(self, store, policy=None, model_def=None) -> None:
        self.store = store
        self.policy = policy
        self.model_def = model_def

    def claim_events(self, limit: int, worker_id: str, lease_seconds: int):
        return self.store.claim_events(limit, worker_id, lease_seconds)

    def process_one(self, event, worker_id: str):
        try:
            if event["event_type"] == "RESPONSE_CHANGED":
                response = self.store.responses[event["payload"]["response_id"]]
                item = self.store.assessment_items[response["assessment_item_id"]]
                for mapping in item["kp_mappings"]:
                    rebuild_student_knowledge(
                        event["payload"]["student_id"], mapping["kp_id"], event["created_at"],
                        self.store, self.policy, self.model_def,
                    )
            self.complete(event["id"], worker_id)
            return True
        except Exception as exc:
            self.fail(event["id"], worker_id, str(exc))
            return False

    def complete(self, event_id: str, worker_id: str) -> None:
        self.store.complete_event(event_id, worker_id)

    def fail(self, event_id: str, worker_id: str, error: str) -> None:
        self.store.fail_event(event_id, worker_id, error)
