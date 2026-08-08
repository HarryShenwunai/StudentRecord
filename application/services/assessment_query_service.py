"""Fresh assessment read queries backed by the shared UoW repositories."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from application.errors import ReadModelUnavailableError


def _factory(target):
    return getattr(target, "uow_factory", target)


class AssessmentQueryService:
    def __init__(self, target) -> None:
        self.target = target
        self.uow_factory = _factory(target)
        self._fake = not hasattr(target, "uow_factory") and not hasattr(target, "transaction")

    def _facts(self) -> dict[str, Any]:
        if self._fake:
            return {
                "assessments": deepcopy(getattr(self.target, "assessments", {})),
                "assessment_items": deepcopy(getattr(self.target, "assessment_items", {})),
                "attempts": deepcopy(getattr(self.target, "attempts", {})),
                "responses": deepcopy(getattr(self.target, "responses", {})),
            }
        try:
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                facts = uow.repositories.mastery.load_facts()
                uow.rollback()
                return facts
        except Exception as exc:  # sanitized at route boundary
            raise ReadModelUnavailableError("assessment read model is temporarily unavailable") from exc

    def list_assessments(self) -> list[dict[str, Any]]:
        rows = list(self._facts().get("assessments", {}).values())
        return sorted(rows, key=lambda row: str(row.get("created_at") or ""), reverse=True)

    def get_assessment(self, assessment_id: str) -> dict[str, Any] | None:
        return self._facts().get("assessments", {}).get(assessment_id)

    def list_items(self, assessment_id: str) -> list[dict[str, Any]]:
        facts = self._facts()
        assessment = facts.get("assessments", {}).get(assessment_id) or {}
        ids = assessment.get("item_ids") or []
        items = facts.get("assessment_items", {})
        return [items[item_id] for item_id in ids if item_id in items]

    def list_attempts(self, assessment_id: str) -> list[dict[str, Any]]:
        rows = [row for row in self._facts().get("attempts", {}).values()
                if row.get("assessment_id") == assessment_id]
        return sorted(rows, key=lambda row: str(row.get("submitted_at") or ""), reverse=True)

    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        return self._facts().get("attempts", {}).get(attempt_id)

    def responses_for_attempt(self, attempt_id: str) -> dict[str, dict[str, Any]]:
        return {
            row.get("assessment_item_id"): row
            for row in self._facts().get("responses", {}).values()
            if row.get("attempt_id") == attempt_id
        }

