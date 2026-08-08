"""Repository for normalized local-media review drafts and outcomes."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import ManualMediaReview


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ManualMediaReviewRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", f"manual-review-{uuid.uuid4().hex}")
        value.setdefault("status", "PENDING_REVIEW")
        value.setdefault("created_at", _now())
        value.setdefault("updated_at", value["created_at"])
        obj = ManualMediaReview(**_filtered(value))
        self.session.add(obj)
        self.session.flush()
        return _as_dict(obj)

    def get(self, review_id: str) -> dict[str, Any] | None:
        return _as_dict(self.session.get(ManualMediaReview, review_id))

    def list(self, *, student_id: str | None = None, owner_id: str | None = None,
             kind: str | None = None, statuses: Iterable[str] | None = None,
             limit: int = 50) -> list[dict[str, Any]]:
        statement = select(ManualMediaReview).order_by(ManualMediaReview.created_at.desc(), ManualMediaReview.id)
        if student_id is not None:
            statement = statement.where(ManualMediaReview.student_id == student_id)
        if owner_id is not None:
            statement = statement.where(ManualMediaReview.owner_id == owner_id)
        if kind is not None:
            statement = statement.where(ManualMediaReview.kind == kind)
        if statuses is not None:
            values = list(statuses)
            if not values:
                return []
            statement = statement.where(ManualMediaReview.status.in_(values))
        rows = self.session.scalars(statement.limit(max(1, min(int(limit), 200))))
        return [_as_dict(row) for row in rows]

    def confirmed_notebook(self, student_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        return self.list(student_id=student_id, kind="WRONG_NOTEBOOK", statuses=("CONFIRMED",), limit=limit)

    def update_draft(self, review_id: str, *, actor_id: str, is_admin: bool = False,
                     **changes: Any) -> dict[str, Any] | None:
        row = self.session.get(ManualMediaReview, review_id)
        if row is None or row.status != "PENDING_REVIEW" or (not is_admin and row.owner_id != actor_id):
            return None
        allowed = {
            "date", "module_name", "content", "correct", "wrong", "total", "notes", "markdown",
        }
        for key, value in changes.items():
            if key in allowed:
                setattr(row, key, value)
        row.updated_at = _now()
        self.session.flush()
        return _as_dict(row)

    def save_ai_draft(self, review_id: str, *, ai_markdown: str,
                      actor_id: str | None = None) -> dict[str, Any] | None:
        """Store an isolated Vision suggestion; never publish parent facts."""
        row = self.session.get(ManualMediaReview, review_id)
        if row is None or row.status != "PENDING_REVIEW":
            return None
        if actor_id and row.owner_id != actor_id:
            return None
        row.ai_markdown = str(ai_markdown or "")[:100_000]
        row.ai_status = "PENDING_REVIEW"
        row.updated_at = _now()
        self.session.flush()
        return _as_dict(row)

    def apply_ai_suggestion(self, review_id: str, *, actor_id: str,
                            is_admin: bool = False) -> dict[str, Any] | None:
        row = self.session.get(ManualMediaReview, review_id)
        if row is None or row.status != "PENDING_REVIEW" or (not is_admin and row.owner_id != actor_id):
            return None
        if not row.ai_markdown:
            return None
        row.markdown = row.ai_markdown
        row.ai_status = "CONFIRMED"
        row.updated_at = _now()
        self.session.flush()
        return _as_dict(row)

    def review(self, review_id: str, *, status: str, reviewer_id: str,
               rejection_reason: str | None = None,
               applied_homework_id: str | None = None,
               wrong_notebook_entry_id: str | None = None) -> dict[str, Any] | None:
        row = self.session.get(ManualMediaReview, review_id)
        if row is None or row.status != "PENDING_REVIEW":
            return None
        if status not in {"CONFIRMED", "REJECTED"}:
            raise ValueError("manual review status must be CONFIRMED or REJECTED")
        row.status = status
        row.reviewer_id = reviewer_id
        row.reviewed_at = _now()
        row.updated_at = row.reviewed_at
        row.rejection_reason = (rejection_reason or "")[:500] if status == "REJECTED" else None
        if applied_homework_id is not None:
            row.applied_homework_id = applied_homework_id
        if wrong_notebook_entry_id is not None:
            row.wrong_notebook_entry_id = wrong_notebook_entry_id
        self.session.flush()
        return _as_dict(row)


def _filtered(value: dict[str, Any]) -> dict[str, Any]:
    names = {column.name for column in ManualMediaReview.__table__.columns}
    return {key: item for key, item in value.items() if key in names}


def _as_dict(row: ManualMediaReview | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
