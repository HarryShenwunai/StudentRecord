"""Dict-backed persistence adapter for assessment and mastery tests."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any


class MemoryAssessmentStore:
    def __init__(self) -> None:
        self.assessments: dict[str, dict[str, Any]] = {}
        self.assessment_items: dict[str, dict[str, Any]] = {}
        self.attempts: dict[str, dict[str, Any]] = {}
        self.responses: dict[str, dict[str, Any]] = {}
        self.outbox: dict[str, dict[str, Any]] = {}
        self.migration_map: dict[tuple[str, str, str], str] = {}
        self.mastery_snapshots: dict[tuple[str, str], dict[str, Any]] = {}
        self.model_runs: dict[str, dict[str, Any]] = {}
        self._sequence = 0

    def new_id(self, prefix: str) -> str:
        self._sequence += 1
        return f"{prefix}-{self._sequence}"

    def save_assessment(self, row: dict[str, Any]) -> None:
        self.assessments[row["id"]] = deepcopy(row)

    def save_item(self, row: dict[str, Any]) -> None:
        self.assessment_items[row["id"]] = deepcopy(row)

    def save_attempt(self, row: dict[str, Any]) -> None:
        self.attempts[row["id"]] = deepcopy(row)

    def save_response(self, row: dict[str, Any]) -> None:
        self.responses[row["id"]] = deepcopy(row)

    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        row = self.attempts.get(attempt_id)
        return deepcopy(row) if row else None

    def get_response_for_item(self, attempt_id: str, assessment_item_id: str) -> dict[str, Any] | None:
        for row in self.responses.values():
            if row["attempt_id"] == attempt_id and row["assessment_item_id"] == assessment_item_id:
                return deepcopy(row)
        return None

    def enqueue_outbox(self, row: dict[str, Any]) -> None:
        self.outbox[row["id"]] = deepcopy(row)

    def claim_events(self, limit: int, worker_id: str, lease_seconds: int) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        claimed = []
        for row in self.outbox.values():
            if len(claimed) >= limit:
                break
            if row.get("processed_at") is None and (
                row.get("lease_until") is None or row["lease_until"] <= now
            ):
                row["lease_token"] = worker_id
                row["lease_until"] = now + timedelta(seconds=lease_seconds)
                claimed.append(deepcopy(row))
        return claimed

    def complete_event(self, event_id: str, worker_id: str) -> None:
        row = self.outbox[event_id]
        if row.get("lease_token") == worker_id:
            row["processed_at"] = datetime.now(timezone.utc)
            row["lease_token"] = ""
            row["lease_until"] = None

    def fail_event(self, event_id: str, worker_id: str, error: str) -> None:
        row = self.outbox[event_id]
        if row.get("lease_token") == worker_id:
            row["attempt_count"] = row.get("attempt_count", 0) + 1
            row["last_error"] = error
            row["lease_token"] = ""
            row["lease_until"] = None
