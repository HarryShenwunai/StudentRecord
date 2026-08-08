"""Read-only evidence reports for Web and CLI consumers.

The worker owns evidence calculation.  Presentation entry points use this
query facade to inspect persisted snapshots and never claim or process outbox
events themselves.
"""

from __future__ import annotations

from typing import Any
from types import SimpleNamespace
from application.errors import ReadModelUnavailableError

from application.services.mastery_service import (
    parent_evidence_report,
    teacher_evidence_report,
)


class EvidenceQueryService:
    """Application read boundary for teacher/parent evidence reports."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def teacher_report(self, student_id: str) -> dict[str, Any]:
        return teacher_evidence_report(student_id, self._view(student_id))

    def parent_report(self, student_id: str) -> dict[str, Any]:
        return parent_evidence_report(student_id, self._view(student_id))

    def _view(self, student_id: str) -> Any:
        """Hydrate a short-lived read view from normalized rows.

        The web process may stay alive while a separate worker commits.  A
        fresh UoW on every query prevents the old compatibility dictionaries
        from becoming a second, stale source of truth.
        """
        factory = getattr(self.store, "uow_factory", None)
        if not callable(factory):
            return self.store
        try:
            with factory() as uow:
                assert uow.repositories is not None
                facts = uow.repositories.mastery.load_facts()
                histories = uow.repositories.mastery.list_snapshot_history(student_id=student_id)
                uow.rollback()
            # Select a complete report row per KP.  The repository includes
            # evidence for the same model_run, so fields cannot be mixed
            # between historical runs.
            snapshots: dict[tuple[str, str], dict[str, Any]] = {}
            for row in histories:
                key = (str(row["student_id"]), str(row["knowledge_point_id"]))
                current = snapshots.get(key)
                marker = (_time_key(row.get("calculated_at")), row.get("id") or "")
                current_marker = (_time_key((current or {}).get("calculated_at")), (current or {}).get("id") or "")
                if current is None or marker >= current_marker:
                    snapshots[key] = dict(row)
            # A history query can be empty on an older migration; only then
            # use normalized latest rows, never the process cache.
            if not snapshots:
                snapshots = dict(facts.get("mastery_snapshots", {}))
            return SimpleNamespace(
                responses=facts.get("responses", {}),
                attempts=facts.get("attempts", {}),
                assessment_items=facts.get("assessment_items", {}),
                mastery_snapshots=snapshots,
            )
        except ReadModelUnavailableError:
            raise
        except Exception as exc:
            raise ReadModelUnavailableError("evidence report is temporarily unavailable") from exc


def _time_key(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")
