"""Mastery override proposal, independent approval and effective-value reads."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from zoneinfo import ZoneInfo
from typing import Any

from application.errors import ConflictError, NotFoundError, ValidationError


def _factory(target):
    return getattr(target, "uow_factory", target)


class MasteryOverrideCommandService:
    def __init__(self, target) -> None:
        self.target = target
        self.uow_factory = _factory(target)

    def propose(self, *, student_id: str, knowledge_point_id: str,
                calculated_value: float | None, override_value: float,
                reason: str, proposer_id: str, effective_from: str | None = None,
                expires_at: str | None = None) -> dict[str, Any]:
        if not reason.strip() or not proposer_id:
            raise ValidationError("reason and proposer are required")
        if override_value is None:
            raise ValidationError("override value is required")
        if not 0 <= float(override_value) <= 1:
            raise ValidationError("override value must be between 0 and 1")
        requested_calculated = calculated_value
        start = _parse_required(effective_from, "effective_from")
        expiry = _parse_required(expires_at, "expires_at")
        if expiry <= start:
            raise ValidationError("expires_at must be after effective_from")
        if calculated_value is not None and not 0 <= float(calculated_value) <= 1:
            raise ValidationError("calculated value must be between 0 and 1")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            if uow.repositories.classic.get_student_option(student_id) is None:
                raise ValidationError("student not found")
            if uow.repositories.classic.get_knowledge_point_option(knowledge_point_id) is None:
                raise ValidationError("knowledge point not found")
            history = uow.repositories.mastery.list_snapshot_history(
                student_id=student_id, knowledge_point_id=knowledge_point_id,
            )
            latest = max(history, key=lambda row: (row.get("calculated_at") or "", row.get("id") or ""), default=None)
            if latest is not None:
                calculated_value = latest.get("mastery_mean")
                if calculated_value is None:
                    raise ValidationError("no completed mastery value is available")
                if requested_calculated is not None and abs(float(requested_calculated) - float(calculated_value)) > 1e-6:
                    raise ValidationError("calculated value does not match the latest mastery snapshot")
            else:
                raise ValidationError("no completed mastery value is available")
            row = uow.repositories.mastery_overrides.add({
                "student_id": student_id, "knowledge_point_id": knowledge_point_id,
                "calculated_value": calculated_value, "override_value": float(override_value),
                "effective_value": calculated_value, "reason": reason,
                "proposer_id": proposer_id, "status": "PENDING_APPROVAL",
                "effective_from": start.isoformat(), "expires_at": expiry.isoformat(),
            })
            uow.repositories.audit.record(
                actor_id=proposer_id, action="MASTERY_OVERRIDE_PROPOSED",
                entity_type="mastery_override", entity_id=row["id"], after=row,
            )
            uow.commit()
            return row

    def approve(self, override_id: str, *, approver_id: str) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.mastery_overrides.get(override_id)
            if row is None:
                raise NotFoundError("override not found")
            if row.get("proposer_id") == approver_id:
                raise ConflictError("proposer and approver must be independent")
            if row.get("status") != "PENDING_APPROVAL":
                raise ConflictError("override is not pending approval")
            # Re-validate both ends at approval time as rows may have been
            # imported or edited by an older deployment since proposal.
            start = _parse_required(row.get("effective_from"), "effective_from")
            expiry = _parse_required(row.get("expires_at"), "expires_at")
            if expiry <= start:
                raise ConflictError("override validity window is invalid")
            now = datetime.now(timezone.utc)
            if expiry <= now:
                raise ConflictError("override validity window has expired")
            result = uow.repositories.mastery_overrides.approve(override_id, approver_id=approver_id)
            uow.repositories.audit.record(
                actor_id=approver_id, action="MASTERY_OVERRIDE_APPROVED",
                entity_type="mastery_override", entity_id=override_id,
                before=row, after=result,
            )
            uow.commit()
            return result

    def revoke(self, override_id: str, *, actor_id: str) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.mastery_overrides.get(override_id)
            if row is None:
                raise NotFoundError("override not found")
            result = uow.repositories.mastery_overrides.revoke(override_id)
            uow.repositories.audit.record(
                actor_id=actor_id, action="MASTERY_OVERRIDE_REVOKED",
                entity_type="mastery_override", entity_id=override_id,
                before=row, after=result,
            )
            uow.commit()
            return result


class MasteryOverrideQueryService:
    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def list(self, *, student_id: str | None = None, knowledge_point_id: str | None = None) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            return uow.repositories.mastery_overrides.list(
                student_id=student_id, knowledge_point_id=knowledge_point_id
            )

    def options(self) -> dict[str, list[dict[str, str]]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            students = uow.repositories.classic.list_student_options()
            knowledge_points = uow.repositories.classic.list_knowledge_point_options()
            uow.rollback()
            return {"students": students, "knowledge_points": knowledge_points}

    def effective(self, student_id: str, knowledge_point_id: str, *, now: datetime | None = None) -> dict[str, Any]:
        if now is not None and (now.tzinfo is None or now.utcoffset() is None):
            now = now.replace(tzinfo=timezone.utc)
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.mastery_overrides.list(
                student_id=student_id, knowledge_point_id=knowledge_point_id
            )
            override = uow.repositories.mastery_overrides.effective(
                student_id, knowledge_point_id, now=now
            )
            if override is not None:
                return {
                    "student_id": student_id, "knowledge_point_id": knowledge_point_id,
                    "calculated": override.get("calculated_value"),
                    "override": override.get("override_value"),
                    "effective": override.get("effective_value"),
                    "status": override.get("status"),
                }
            latest = rows[0] if rows else None
            if latest is not None:
                status = latest.get("status")
                starts = latest.get("effective_from")
                expires = latest.get("expires_at")
                now_value = now or datetime.now(timezone.utc)
                try:
                    not_started = starts and now_value < datetime.fromisoformat(str(starts).replace("Z", "+00:00"))
                    expired = expires and now_value >= datetime.fromisoformat(str(expires).replace("Z", "+00:00"))
                except ValueError:
                    not_started = False
                    expired = False
                if status in {"APPROVED", "PENDING_APPROVAL", "REVOKED", "CALCULATED"} and (status != "APPROVED" or expired or not_started):
                    status = "CALCULATED"
                return {
                    "student_id": student_id, "knowledge_point_id": knowledge_point_id,
                    "calculated": latest.get("calculated_value"), "override": latest.get("override_value"),
                    "effective": latest.get("calculated_value"), "status": status,
                }
            return {
                "student_id": student_id, "knowledge_point_id": knowledge_point_id,
                "calculated": None, "override": None, "effective": None,
                "status": "CALCULATED",
            }


def _parse_required(value: str | None, field: str) -> datetime:
    if not value:
        raise ValidationError(f"{field} is required")
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        # HTML datetime-local controls intentionally omit an offset.  Resolve
        # them in the configured school timezone, rejecting nonexistent or
        # ambiguous DST wall times instead of silently shifting the window.
        zone_name = (os.environ.get("SCHOOL_TIMEZONE") or "Europe/London").strip()
        try:
            zone = ZoneInfo(zone_name)
        except Exception as exc:
            raise ValidationError(f"{field} timezone configuration is invalid") from exc
        first = parsed.replace(tzinfo=zone, fold=0)
        second = parsed.replace(tzinfo=zone, fold=1)
        if first.utcoffset() != second.utcoffset():
            raise ValidationError(f"{field} is ambiguous during daylight-saving time")
        roundtrip = first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
        if roundtrip != parsed:
            raise ValidationError(f"{field} does not exist in the configured timezone")
        parsed = first
    return parsed.astimezone(timezone.utc)
